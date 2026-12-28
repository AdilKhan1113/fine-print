"""Fine Print reads the emails about new prices and new terms, and links every figure to its sentence."""

import os

# LangChain can send every prompt to a tracing service when one of these is set on the machine. The
# prompts hold private mail, so this process never does.
for _name in (
    "LANGSMITH_TRACING",
    "LANGSMITH_TRACING_V2",
    "LANGCHAIN_TRACING",
    "LANGCHAIN_TRACING_V2",
):
    os.environ[_name] = "false"
