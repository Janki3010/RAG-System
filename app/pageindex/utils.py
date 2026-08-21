import litellm
import logging
import os
import re
import inspect
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import datetime
import time
import json
import PyPDF2
import copy
import asyncio
import pymupdf
from io import BytesIO
from dotenv import load_dotenv
load_dotenv()
import logging
import yaml
from pathlib import Path
from types import SimpleNamespace as config
from typing import Optional

# Backward compatibility: support CHATGPT_API_KEY as alias for OPENAI_API_KEY
if not os.getenv("OPENAI_API_KEY") and os.getenv("CHATGPT_API_KEY"):
    os.environ["OPENAI_API_KEY"] = os.getenv("CHATGPT_API_KEY")

litellm.drop_params = True


# -----------------------------------------------------------------------------
# PageIndex LLM logging helpers
# -----------------------------------------------------------------------------
# Pageindex's llm_completion / llm_acompletion helpers are called from many
# sites across page_index.py without a task_id parameter. To avoid threading
# task_id through every call site, we use a contextvar that top-level entry
# points (ingest/query in PageIndexService) set for the duration of their work.
# Each LLM helper consults the contextvar and — when populated — creates/updates
# an llm_logs row for every call so pageindex costs are never dropped.
# -----------------------------------------------------------------------------

_pageindex_log_ctx: ContextVar[Optional[dict]] = ContextVar(
    "_pageindex_log_ctx", default=None
)


@contextmanager
def pageindex_log_context(
    task_id: Optional[str] = None,
    product_id: Optional[str] = None,
    function_key: Optional[str] = None,
    claim_id: Optional[str] = None,
    file_entity_id: Optional[str] = None,
    file_entity_type: Optional[str] = None,
):
    print("pageindex_log_context")
    """Set a pageindex logging context for the duration of the block.

    We activate the context whenever *either* task_id or product_id is
    provided, so global (no-task) reference ingestion still gets logged
    under the owning product.
    """
    if not task_id and not product_id:
        yield
        return
    token = _pageindex_log_ctx.set({
        "task_id": task_id,
        "product_id": product_id,
        "function_key": function_key,
        "claim_id": claim_id,
        "file_entity_id": file_entity_id,
        "file_entity_type": file_entity_type,
    })
    try:
        yield
    finally:
        _pageindex_log_ctx.reset(token)


def _extract_usage(response):
    print("_extract_usage")
    """Return (prompt_tokens, completion_tokens, total_tokens, model_request_id) from an LLM response."""
    usage = getattr(response, "usage", None)
    prompt_tokens = 0
    completion_tokens = 0
    total_tokens = 0
    if usage is not None:
        prompt_tokens = int(
            getattr(usage, "prompt_tokens", None)
            or getattr(usage, "input_tokens", None)
            or 0
        )
        completion_tokens = int(
            getattr(usage, "completion_tokens", None)
            or getattr(usage, "output_tokens", None)
            or 0
        )
        total_tokens = int(
            getattr(usage, "total_tokens", None)
            or (prompt_tokens + completion_tokens)
        )
    model_request_id = getattr(response, "id", None) or ""
    return prompt_tokens, completion_tokens, total_tokens, model_request_id


def _log_pageindex_call(
    model: str,
    prompt: str,
    response_text: str,
    response,
    prompt_name: str = "PAGEINDEX",
):
    print("_log_pageindex_call")
    """Create+update an llm_logs row for a pageindex LLM call (best-effort)."""
    ctx = _pageindex_log_ctx.get()
    if not ctx or (not ctx.get("task_id") and not ctx.get("product_id")):
        return
    try:
        from app.config.constants import FunctionKeyConstants
        from app.services.ai_service import AIService
        from app.services.llm_logging_service import LLMLoggingService

        llm_logging_service = LLMLoggingService()
        ai_service = AIService()
        _, llm_name = ai_service.get_provider_info(model)

        log_entry, llm_log_link_entry = llm_logging_service.create_llm_log(
            task_id=ctx.get("task_id"),
            product_id=ctx.get("product_id"),
            llm_name=llm_name,
            model_name=model,
            function_key=ctx.get("function_key") or FunctionKeyConstants.VALIDATION,
            claim_id=ctx.get("claim_id"),
            file_entity_id=ctx.get("file_entity_id"),
            file_entity_type=ctx.get("file_entity_type"),
        )

        prompt_tokens, completion_tokens, total_tokens, model_request_id = _extract_usage(response)
        price_metadata, total_cost = ai_service.compute_costs(
            model, prompt_tokens, completion_tokens, 0
        )
        log_data = {
            "model_request_id": model_request_id,
            "request": {"prompt": prompt, "model": model},
            "response": {"text": response_text},
            "prompt_name": prompt_name,
            "prompt_tokens": prompt_tokens,
            "completion_tokens": completion_tokens,
            "total_tokens": total_tokens,
            "price_metadata": price_metadata,
            "total_cost_usd": total_cost,
        }
        llm_logging_service.update_llm_log(
            log_entry.id, log_data, llm_log_link_entry.id
        )
    except Exception as log_error:
        logging.error(f"Failed to log pageindex LLM call: {log_error}")


def count_tokens(text, model=None):
    print("count_tokens")
    if not text:
        return 0
    return litellm.token_counter(model=model, text=text)


def llm_completion(model, prompt, chat_history=None, return_finish_reason=False, prompt_name=None):
    print("llm_completion")
    if model:
        model = model.removeprefix("litellm/")
    max_retries = 10
    messages = (
        list(chat_history) + [{"role": "user", "content": prompt}]
        if chat_history
        else [{"role": "user", "content": prompt}]
    )
    if not prompt_name:
        frame = inspect.currentframe()
        try:
            caller = frame.f_back if frame else None
            prompt_name = caller.f_code.co_name if caller else "default"
        finally:
            del frame
    if not prompt_name.startswith("PAGEINDEX_"):
        prompt_name = f"PAGEINDEX_{prompt_name}"
    for i in range(max_retries):
        try:
            response = litellm.completion(
                model=model,
                messages=messages,
                temperature=0,
            )
            content = response.choices[0].message.content or ""
            _log_pageindex_call(model, prompt, content, response, prompt_name=prompt_name)
            if return_finish_reason:
                finish_reason = (
                    "max_output_reached"
                    if response.choices[0].finish_reason == "length"
                    else "finished"
                )
                return content, finish_reason
            return content
        except Exception as e:
            print('************* Retrying *************')
            logging.error(f"Error: {e}")
            if i < max_retries - 1:
                time.sleep(1)
            else:
                logging.error('Max retries reached for prompt: ')
                if return_finish_reason:
                    return "", "error"
                return ""


async def llm_acompletion(model, prompt, prompt_name=None):
    print("llm_acompletion")
    if model:
        model = model.removeprefix("litellm/")
    max_retries = 10
    messages = [{"role": "user", "content": prompt}]
    if not prompt_name:
        frame = inspect.currentframe()
        try:
            caller = frame.f_back if frame else None
            prompt_name = caller.f_code.co_name if caller else "default_async"
        finally:
            del frame
    if not prompt_name.startswith("PAGEINDEX_"):
        prompt_name = f"PAGEINDEX_{prompt_name}"
    for i in range(max_retries):
        try:
            response = await litellm.acompletion(
                model=model,
                messages=messages,
                temperature=0,
            )
            content = response.choices[0].message.content or ""
            _log_pageindex_call(model, prompt, content, response, prompt_name=prompt_name)
            return content
        except Exception as e:
            print('************* Retrying *************')
            logging.error(f"Error: {e}")
            if i < max_retries - 1:
                await asyncio.sleep(1)
            else:
                logging.error('Max retries reached for prompt: ')
                return ""


def get_json_content(response):
    print("get_json_content")
    start_idx = response.find("```json")
    if start_idx != -1:
        start_idx += 7
        response = response[start_idx:]

    end_idx = response.rfind("```")
    if end_idx != -1:
        response = response[:end_idx]

    json_content = response.strip()
    return json_content


def _fix_json_with_ai(broken_json: str, model: str | None = None) -> dict:
    print("_fix_json_with_ai")
    """
    Use an LLM to fix malformed JSON as a last-resort fallback.
    Returns the parsed dict, or empty dict on failure.
    """
    try:
        fix_prompt = (
            "The following text is supposed to be valid JSON but has formatting errors. "
            "Fix it and return ONLY the corrected, valid JSON. "
            "Preserve all keys and values exactly as they appear. "
            "Fix syntax issues like: missing/extra commas, unquoted keys, trailing commas, "
            "unclosed brackets/braces, single quotes instead of double quotes, "
            "unescaped special characters in strings.\n\n"
            f"{broken_json}"
        )
        # Reuse the page-index model path so JSON repair does not depend on a
        # separately provisioned hardcoded model.
        from app.config.settings import settings
        model = model or settings.PAGE_INDEX_MODEL
        response = litellm.completion(
            model=model,
            messages=[{"role": "user", "content": fix_prompt}],
            temperature=0,
            response_format={"type": "json_object"},
        )
        fixed_content = (response.choices[0].message.content or "").strip()

        _log_pageindex_call(model, fix_prompt, fixed_content, response, prompt_name="PAGEINDEX_FIX_JSON")
        result = json.loads(fixed_content)
        logging.info("Successfully fixed JSON with AI fallback")
        return result
    except Exception as e:
        logging.error(f"AI JSON fix also failed: {e}")
        return {}


def extract_json(content):
    print("extract_json")
    try:
        # First, try to extract JSON enclosed within ```json and ```
        start_idx = content.find("```json")
        if start_idx != -1:
            start_idx += 7  # Adjust index to start after the delimiter
            end_idx = content.rfind("```")
            json_content = content[start_idx:end_idx].strip()
        else:
            # If no delimiters, assume entire content could be JSON
            json_content = content.strip()

        # Clean up common issues that might cause parsing errors
        json_content = json_content.replace('None', 'null')  # Replace Python None with JSON null
        json_content = json_content.replace('\n', ' ').replace('\r', ' ')  # Remove newlines
        json_content = ' '.join(json_content.split())  # Normalize whitespace

        # Attempt to parse and return the JSON object
        return json.loads(json_content)
    except json.JSONDecodeError as e:
        logging.error(f"Failed to extract JSON: {e}")
        # Try to clean up the content further if initial parsing fails
        try:
            # Remove any trailing commas before closing brackets/braces
            json_content = json_content.replace(',]', ']').replace(',}', '}')
            return json.loads(json_content)
        except:
            logging.error("Failed to parse JSON even after cleanup — trying AI fix...")
            return _fix_json_with_ai(json_content)
    except Exception as e:
        logging.error(f"Unexpected error while extracting JSON: {e}")
        return {}

def write_node_id(data, node_id=0):
    print("write_node_id")
    if isinstance(data, dict):
        data['node_id'] = str(node_id).zfill(4)
        node_id += 1
        for key in list(data.keys()):
            if 'nodes' in key:
                node_id = write_node_id(data[key], node_id)
    elif isinstance(data, list):
        for index in range(len(data)):
            node_id = write_node_id(data[index], node_id)
    return node_id

def get_nodes(structure):
    print("get_nodes")
    if isinstance(structure, dict):
        structure_node = copy.deepcopy(structure)
        structure_node.pop('nodes', None)
        nodes = [structure_node]
        for key in list(structure.keys()):
            if 'nodes' in key:
                nodes.extend(get_nodes(structure[key]))
        return nodes
    elif isinstance(structure, list):
        nodes = []
        for item in structure:
            nodes.extend(get_nodes(item))
        return nodes

def structure_to_list(structure):
    print("structure_to_list")
    if isinstance(structure, dict):
        nodes = []
        nodes.append(structure)
        if 'nodes' in structure:
            nodes.extend(structure_to_list(structure['nodes']))
        return nodes
    elif isinstance(structure, list):
        nodes = []
        for item in structure:
            nodes.extend(structure_to_list(item))
        return nodes


def get_leaf_nodes(structure):
    print("get_leaf_nodes")
    if isinstance(structure, dict):
        if not structure['nodes']:
            structure_node = copy.deepcopy(structure)
            structure_node.pop('nodes', None)
            return [structure_node]
        else:
            leaf_nodes = []
            for key in list(structure.keys()):
                if 'nodes' in key:
                    leaf_nodes.extend(get_leaf_nodes(structure[key]))
            return leaf_nodes
    elif isinstance(structure, list):
        leaf_nodes = []
        for item in structure:
            leaf_nodes.extend(get_leaf_nodes(item))
        return leaf_nodes

def is_leaf_node(data, node_id):
    # Helper function to find the node by its node_id
    print("is_leaf_node")
    def find_node(data, node_id):
        print("find_node")
        if isinstance(data, dict):
            if data.get('node_id') == node_id:
                return data
            for key in data.keys():
                if 'nodes' in key:
                    result = find_node(data[key], node_id)
                    if result:
                        return result
        elif isinstance(data, list):
            for item in data:
                result = find_node(item, node_id)
                if result:
                    return result
        return None

    # Find the node with the given node_id
    node = find_node(data, node_id)

    # Check if the node is a leaf node
    if node and not node.get('nodes'):
        return True
    return False

def get_last_node(structure):
    print("get_last_node")
    return structure[-1]


def extract_text_from_pdf(pdf_path):
    print("extract_text_from_pdf")
    pdf_reader = PyPDF2.PdfReader(pdf_path)
    ###return text not list
    text=""
    for page_num in range(len(pdf_reader.pages)):
        page = pdf_reader.pages[page_num]
        text+=page.extract_text()
    return text

def get_pdf_title(pdf_path):
    print("get_pdf_title")
    pdf_reader = PyPDF2.PdfReader(pdf_path)
    meta = pdf_reader.metadata
    title = meta.title if meta and meta.title else 'Untitled'
    return title

def get_text_of_pages(pdf_path, start_page, end_page, tag=True):
    print("get_text_of_pages")
    pdf_reader = PyPDF2.PdfReader(pdf_path)
    text = ""
    for page_num in range(start_page-1, end_page):
        page = pdf_reader.pages[page_num]
        page_text = page.extract_text()
        if tag:
            text += f"<start_index_{page_num+1}>\n{page_text}\n<end_index_{page_num+1}>\n"
        else:
            text += page_text
    return text

def get_first_start_page_from_text(text):
    print("get_first_start_page_from_text")
    start_page = -1
    start_page_match = re.search(r'<start_index_(\d+)>', text)
    if start_page_match:
        start_page = int(start_page_match.group(1))
    return start_page

def get_last_start_page_from_text(text):
    print("get_last_start_page_from_text")
    start_page = -1
    # Find all matches of start_index tags
    start_page_matches = re.finditer(r'<start_index_(\d+)>', text)
    # Convert iterator to list and get the last match if any exist
    matches_list = list(start_page_matches)
    if matches_list:
        start_page = int(matches_list[-1].group(1))
    return start_page


def sanitize_filename(filename, replacement='-'):
    # In Linux, only '/' and '\0' (null) are invalid in filenames.
    # Null can't be represented in strings, so we only handle '/'.
    print("sanitize_filename")
    return filename.replace('/', replacement)

def get_pdf_name(pdf_path):
    # Extract PDF name
    print("get_pdf_name")
    if isinstance(pdf_path, str):
        pdf_name = os.path.basename(pdf_path)
    elif isinstance(pdf_path, BytesIO):
        pdf_reader = PyPDF2.PdfReader(pdf_path)
        meta = pdf_reader.metadata
        pdf_name = meta.title if meta and meta.title else 'Untitled'
        pdf_name = sanitize_filename(pdf_name)
    return pdf_name


class JsonLogger:
    def __init__(self, file_path):
        # Extract PDF name for logger name
        print("__init__")
        pdf_name = get_pdf_name(file_path)

        current_time = datetime.now().strftime("%Y%m%d_%H%M%S")
        self.filename = f"{pdf_name}_{current_time}.json"
        os.makedirs("./logs", exist_ok=True)
        # Initialize empty list to store all messages
        self.log_data = []

    def log(self, level, message, **kwargs):
        print("log")
        if isinstance(message, dict):
            self.log_data.append(message)
        else:
            self.log_data.append({'message': message})
        # Add new message to the log data

        # Write entire log data to file
        with open(self._filepath(), "w") as f:
            json.dump(self.log_data, f, indent=2)

    def info(self, message, **kwargs):
        print("info")
        self.log("INFO", message, **kwargs)

    def error(self, message, **kwargs):
        print("error")
        self.log("ERROR", message, **kwargs)

    def debug(self, message, **kwargs):
        print("debug")
        self.log("DEBUG", message, **kwargs)

    def exception(self, message, **kwargs):
        print("exception")
        kwargs["exception"] = True
        self.log("ERROR", message, **kwargs)

    def _filepath(self):
        print("_filepath")
        return os.path.join("logs", self.filename)




def list_to_tree(data):
    print("list_to_tree")
    def get_parent_structure(structure):
        print("get_parent_structure")
        """Helper function to get the parent structure code"""
        if not structure:
            return None
        parts = str(structure).split('.')
        return '.'.join(parts[:-1]) if len(parts) > 1 else None

    # First pass: Create nodes and track parent-child relationships
    nodes = {}
    root_nodes = []

    for item in data:
        structure = item.get('structure')
        start_index = item.get('start_index')
        end_index = item.get('end_index')
        if start_index is not None and end_index is not None and start_index > end_index:
            start_index, end_index = end_index, start_index
        node = {
            'title': item.get('title'),
            'start_index': start_index,
            'end_index': end_index,
            'nodes': []
        }

        nodes[structure] = node

        # Find parent
        parent_structure = get_parent_structure(structure)

        if parent_structure:
            # Add as child to parent if parent exists
            if parent_structure in nodes:
                nodes[parent_structure]['nodes'].append(node)
            else:
                root_nodes.append(node)
        else:
            # No parent, this is a root node
            root_nodes.append(node)

    # Helper function to clean empty children arrays
    def clean_node(node):
        print("clean_node")
        if not node['nodes']:
            del node['nodes']
        else:
            for child in node['nodes']:
                clean_node(child)
        return node

    # Clean and return the tree
    return [clean_node(node) for node in root_nodes]

def add_preface_if_needed(data):
    print("add_preface_if_needed")
    if not isinstance(data, list) or not data:
        return data

    if data[0]['physical_index'] is not None and data[0]['physical_index'] > 1:
        preface_node = {
            "structure": "0",
            "title": "Preface",
            "physical_index": 1,
        }
        data.insert(0, preface_node)
    return data



def get_page_tokens(pdf_path, model=None, pdf_parser="PyPDF2"):
    print("get_page_tokens")
    if pdf_parser == "PyPDF2":
        pdf_reader = PyPDF2.PdfReader(pdf_path)
        page_list = []
        for page_num in range(len(pdf_reader.pages)):
            page = pdf_reader.pages[page_num]
            page_text = page.extract_text()
            token_length = litellm.token_counter(model=model, text=page_text)
            page_list.append((page_text, token_length))
        return page_list
    elif pdf_parser == "PyMuPDF":
        if isinstance(pdf_path, BytesIO):
            pdf_stream = pdf_path
            doc = pymupdf.open(stream=pdf_stream, filetype="pdf")
        elif isinstance(pdf_path, str) and os.path.isfile(pdf_path) and pdf_path.lower().endswith(".pdf"):
            doc = pymupdf.open(pdf_path)
        page_list = []
        for page in doc:
            page_text = page.get_text()
            token_length = litellm.token_counter(model=model, text=page_text)
            page_list.append((page_text, token_length))
        return page_list
    else:
        raise ValueError(f"Unsupported PDF parser: {pdf_parser}")


def get_page_tokens_from_rows(rows, model=None):
    print("get_page_tokens_from_rows")
    page_list = []
    for page_text in rows:
        token_length = litellm.token_counter(model=model, text=page_text)
        page_list.append((page_text, token_length))
    return page_list


def get_text_of_pdf_pages(pdf_pages, start_page, end_page):
    print("get_text_of_pdf_pages")
    text = ""
    for page_num in range(start_page-1, end_page):
        text += pdf_pages[page_num][0]
    return text

def get_text_of_pdf_pages_with_labels(pdf_pages, start_page, end_page):
    print("get_text_of_pdf_pages_with_labels")
    text = ""
    for page_num in range(start_page-1, end_page):
        text += f"<physical_index_{page_num+1}>\n{pdf_pages[page_num][0]}\n<physical_index_{page_num+1}>\n"
    return text

def get_number_of_pages(pdf_path):
    print("get_number_of_pages")
    pdf_reader = PyPDF2.PdfReader(pdf_path)
    num = len(pdf_reader.pages)
    return num



def post_processing(structure, end_physical_index):
    # First convert page_number to start_index in flat list
    print("post_processing")
    for i, item in enumerate(structure):
        item['start_index'] = item.get('physical_index')
        if i < len(structure) - 1:
            if structure[i + 1].get('appear_start') == 'yes':
                item['end_index'] = structure[i + 1]['physical_index']-1
            else:
                item['end_index'] = structure[i + 1]['physical_index']
        else:
            item['end_index'] = end_physical_index
    tree = list_to_tree(structure)
    if len(tree)!=0:
        return tree
    else:
        ### remove appear_start
        for node in structure:
            node.pop('appear_start', None)
            node.pop('physical_index', None)
        return structure

def clean_structure_post(data):
    print("clean_structure_post")
    if isinstance(data, dict):
        data.pop('page_number', None)
        data.pop('start_index', None)
        data.pop('end_index', None)
        if 'nodes' in data:
            clean_structure_post(data['nodes'])
    elif isinstance(data, list):
        for section in data:
            clean_structure_post(section)
    return data

def remove_fields(data, fields=['text']):
    print("remove_fields")
    if isinstance(data, dict):
        return {k: remove_fields(v, fields)
            for k, v in data.items() if k not in fields}
    elif isinstance(data, list):
        return [remove_fields(item, fields) for item in data]
    return data

def print_toc(tree, indent=0):
    print("print_toc")
    for node in tree:
        print('  ' * indent + node['title'])
        if node.get('nodes'):
            print_toc(node['nodes'], indent + 1)

def print_json(data, max_len=40, indent=2):
    print("print_json")
    def simplify_data(obj):
        print("simplify_data")
        if isinstance(obj, dict):
            return {k: simplify_data(v) for k, v in obj.items()}
        elif isinstance(obj, list):
            return [simplify_data(item) for item in obj]
        elif isinstance(obj, str) and len(obj) > max_len:
            return obj[:max_len] + '...'
        else:
            return obj

    simplified = simplify_data(data)
    print(json.dumps(simplified, indent=indent, ensure_ascii=False))


def remove_structure_text(data):
    print("remove_structure_text")
    if isinstance(data, dict):
        data.pop('text', None)
        if 'nodes' in data:
            remove_structure_text(data['nodes'])
    elif isinstance(data, list):
        for item in data:
            remove_structure_text(item)
    return data


def check_token_limit(structure, limit=110000):
    print("check_token_limit")
    list = structure_to_list(structure)
    for node in list:
        num_tokens = count_tokens(node['text'], model='gpt-4o')
        if num_tokens > limit:
            print(f"Node ID: {node['node_id']} has {num_tokens} tokens")
            print("Start Index:", node['start_index'])
            print("End Index:", node['end_index'])
            print("Title:", node['title'])
            print("\n")


def convert_physical_index_to_int(data):
    print("convert_physical_index_to_int")
    if isinstance(data, list):
        for i in range(len(data)):
            # Check if item is a dictionary and has 'physical_index' key
            if isinstance(data[i], dict) and 'physical_index' in data[i]:
                if isinstance(data[i]['physical_index'], str):
                    if data[i]['physical_index'].startswith('<physical_index_'):
                        data[i]['physical_index'] = int(data[i]['physical_index'].split('_')[-1].rstrip('>').strip())
                    elif data[i]['physical_index'].startswith('physical_index_'):
                        data[i]['physical_index'] = int(data[i]['physical_index'].split('_')[-1].strip())
    elif isinstance(data, str):
        if data.startswith('<physical_index_'):
            data = int(data.split('_')[-1].rstrip('>').strip())
        elif data.startswith('physical_index_'):
            data = int(data.split('_')[-1].strip())
        # Check data is int
        if isinstance(data, int):
            return data
        else:
            return None
    return data


def convert_page_to_int(data):
    print("convert_page_to_int")
    for item in data:
        if 'page' in item and isinstance(item['page'], str):
            try:
                item['page'] = int(item['page'])
            except ValueError:
                # Keep original value if conversion fails
                pass
    return data


def add_node_text(node, pdf_pages):
    print("add_node_text")
    if isinstance(node, dict):
        start_page = node.get('start_index')
        end_page = node.get('end_index')
        node['text'] = get_text_of_pdf_pages(pdf_pages, start_page, end_page)
        if 'nodes' in node:
            add_node_text(node['nodes'], pdf_pages)
    elif isinstance(node, list):
        for index in range(len(node)):
            add_node_text(node[index], pdf_pages)
    return


def add_node_text_with_labels(node, pdf_pages):
    print("add_node_text_with_labels")
    if isinstance(node, dict):
        start_page = node.get('start_index')
        end_page = node.get('end_index')
        node['text'] = get_text_of_pdf_pages_with_labels(pdf_pages, start_page, end_page)
        if 'nodes' in node:
            add_node_text_with_labels(node['nodes'], pdf_pages)
    elif isinstance(node, list):
        for index in range(len(node)):
            add_node_text_with_labels(node[index], pdf_pages)
    return


async def generate_node_summary(node, model=None):
    print("generate_node_summary")
    prompt = f"""You are given a part of a document, your task is to generate a description of the partial document about what are main points covered in the partial document.

    Partial Document Text: {node['text']}

    Directly return the description, do not include any other text.
    """
    response = await llm_acompletion(model, prompt)
    return response


async def generate_summaries_for_structure(structure, model=None):
    print("generate_summaries_for_structure")
    nodes = structure_to_list(structure)
    tasks = [generate_node_summary(node, model=model) for node in nodes]
    summaries = await asyncio.gather(*tasks)

    for node, summary in zip(nodes, summaries):
        node['summary'] = summary
    return structure


def create_clean_structure_for_description(structure):
    print("create_clean_structure_for_description")
    """
    Create a clean structure for document description generation,
    excluding unnecessary fields like 'text'.
    """
    if isinstance(structure, dict):
        clean_node = {}
        # Only include essential fields for description
        for key in ['title', 'node_id', 'summary', 'prefix_summary']:
            if key in structure:
                clean_node[key] = structure[key]

        # Recursively process child nodes
        if 'nodes' in structure and structure['nodes']:
            clean_node['nodes'] = create_clean_structure_for_description(structure['nodes'])

        return clean_node
    elif isinstance(structure, list):
        return [create_clean_structure_for_description(item) for item in structure]
    else:
        return structure


def generate_doc_description(structure, model=None):
    print("generate_doc_description")
    prompt = f"""Your are an expert in generating descriptions for a document.
    You are given a structure of a document. Your task is to generate a one-sentence description for the document, which makes it easy to distinguish the document from other documents.

    Document Structure: {structure}

    Directly return the description, do not include any other text.
    """
    response = llm_completion(model, prompt)
    return response


def reorder_dict(data, key_order):
    print("reorder_dict")
    if not key_order:
        return data
    return {key: data[key] for key in key_order if key in data}


def format_structure(structure, order=None):
    print("format_structure")
    if not order:
        return structure
    if isinstance(structure, dict):
        if 'nodes' in structure:
            structure['nodes'] = format_structure(structure['nodes'], order)
        if not structure.get('nodes'):
            structure.pop('nodes', None)
        structure = reorder_dict(structure, order)
    elif isinstance(structure, list):
        structure = [format_structure(item, order) for item in structure]
    return structure

def get_page_numbers_from_query_response(response):
    print("get_page_numbers_from_query_response")
    """Extract unique page numbers from node_list page ranges (e.g. '1-3' -> 1, 2, 3)."""
    node_list = response.get('node_list', [])
    unique_pages = set()
    for item in node_list:
        pages_str = item.get('pages', '')
        if '-' in pages_str:
            parts = pages_str.split('-', 1)
            try:
                start, end = int(parts[0].strip()), int(parts[1].strip())
                unique_pages.update(range(start, end + 1))
            except (ValueError, IndexError):
                pass
    return sorted(unique_pages)