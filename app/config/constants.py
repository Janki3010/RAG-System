from dataclasses import dataclass


@dataclass
class ProcessingStatusConstants:
    PENDING: str = "pending"
    PROCESSING: str = "processing"
    COMPLETED: str = "completed"
    FAILED: str = "failed"
    MAPPED: str = "mapped"
    VALIDATING: str = "validating"
    SKIPPED: str = "skipped"

@dataclass
class PageIndexConfig:
    model: str
    toc_check_page_num: int
    max_page_num_each_node: int
    max_token_num_each_node: int
    if_add_node_id: bool
    if_add_node_summary: bool
    if_add_doc_description: bool
    if_add_node_text: bool