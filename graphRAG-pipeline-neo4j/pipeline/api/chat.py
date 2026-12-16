"""Answers a chat question with the query agent (graph search, symbol lookup, findings tools)."""
from ..llm_setup.llm import get_llm
from .schemas import ChatRequest, ChatResponse, ChatStep

MAX_STEPS = 30
MAX_INPUT = 500
MAX_OUTPUT = 2000


def build_prompt(request: ChatRequest) -> str:
    *history, last = request.messages
    prompt = last.content
    if history:
        past = "\n".join(f"{m.role}: {m.content}" for m in history)
        prompt = f"Conversation so far:\n{past}\n\nAnswer this new question:\n{last.content}"
    if request.notes:
        prompt = f"The user describes this project: {request.notes}\n\n{prompt}"
    if request.repo:
        prefix = request.repo.strip("/") + "/"
        prompt = (f"The question is about the scanned repository whose files start with `{prefix}`. "
                  f"Limit findings and dependency tools to it (file=\"{prefix}\").\n\n{prompt}")
    return prompt


def _clip(text: str, limit: int) -> str:
    return text if len(text) <= limit else text[:limit] + " ..."


def tool_steps(messages) -> list[ChatStep]:
    """The tool calls of a run, in order, each with what came back."""
    parts = [part for message in messages for part in message.parts]
    # A retry prompt is how a failed or malformed call comes back.
    results = {p.tool_call_id: p for p in parts if p.part_kind in ("tool-return", "retry-prompt")}
    steps = []
    for call in (p for p in parts if p.part_kind == "tool-call"):
        result = results.get(call.tool_call_id)
        steps.append(ChatStep(
            tool=call.tool_name,
            input=_clip(", ".join(f"{k}: {v}" for k, v in call.args_as_dict().items() if v is not None), MAX_INPUT),
            output=_clip(str(result.content), MAX_OUTPUT) if result else "",
            failed=result is None or result.part_kind == "retry-prompt",
        ))
    return steps[:MAX_STEPS]


async def answer(request: ChatRequest) -> ChatResponse:
    llm, _, _ = get_llm(request.model)
    run = await llm.arun_agent(llm.create_query_agent(), build_prompt(request), label="chat")
    return ChatResponse(answer=run.output, steps=tool_steps(run.all_messages()))
