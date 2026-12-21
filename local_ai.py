"""Optional local inference. Only the text entered in the description is sent to Qwen."""
from functools import lru_cache
from pathlib import Path
from threading import Lock
import json

from fastapi import HTTPException

LOCK = Lock()
MODEL = Path(__file__).with_name("qwen.gguf")
GRAMMAR = r'''
root ::= "[" (action ", "){0,7} check "]"
action ::= "[\"click\", " item ", \"\"]" | "[\"fill\", " item ", " item "]"
check ::= "[\"visible\", " item ", \"\"]" | "[\"text\", " item ", " item "]"
item ::= "\"" [^"\\|\x00-\x1F]{1,60} "\""
'''


@lru_cache(maxsize=1)
def engine():
    from llama_cpp import Llama
    return Llama(model_path=str(MODEL), n_ctx=2048, n_threads=4, verbose=False, seed=42)


def generate(prompt):
    if not MODEL.exists():
        raise HTTPException(503, "Run SetupAI.cmd once to install the optional Qwen model.")
    try:
        from llama_cpp import LlamaGrammar
        with LOCK:
            llm = engine()
            request = """<|im_start|>system
Convert a UI test instruction to a JSON list. Every item is [action, CSS selector, value]. Preserve all selectors exactly. Use empty value for click or visible. End with text or visible. No explanations.<|im_end|>
<|im_start|>user
Fill #search with books and click #go then verify h2 reads Results<|im_end|>
<|im_start|>assistant
[["fill", "#search", "books"], ["click", "#go", ""], ["text", "h2", "Results"]]<|im_end|>
<|im_start|>user
Verify #logo is visible<|im_end|>
<|im_start|>assistant
[["visible", "#logo", ""]]<|im_end|>
<|im_start|>user
""" + prompt + """<|im_end|>
<|im_start|>assistant
"""
            result = llm(request, max_tokens=300, temperature=0,
                         grammar=LlamaGrammar.from_string(GRAMMAR, verbose=False))
            items = json.loads(result["choices"][0]["text"])
            return [dict(action=a, selector=s, value=v) for a, s, v in items]
    except (ImportError, OSError, RuntimeError, ValueError, TypeError) as e:
        raise HTTPException(503, "Local inference failed. Check SetupAI.cmd or shorten the request.") from e

