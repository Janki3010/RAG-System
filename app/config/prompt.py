from app.config.base_prompts import BasePrompts


class Prompts(BasePrompts):
    RETRIEVE_RES_PROMPT = """
    You are an AI assistant that answers questions based on the provided document context.

    Context:
    {text}

    Question:
    {query_string}

    Answer:
    """
