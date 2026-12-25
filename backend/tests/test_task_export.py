"""A whole task as a file to read: Markdown, Word, PDF and HTML of the same words."""

from __future__ import annotations

import asyncio
import io
import time

import pytest
from docx import Document
from fastapi.testclient import TestClient
from pypdf import PdfReader

from app import api_chat
from app.agent.events import ChatMessage, ToolCall
from app.agent.verify import feedback_message
from app.conversation_io import export_blocks, export_body
from app.memory.db import SessionStore
from app.memory.tree import PathEntry
from app.reports import markdown_to_html, render_docx, render_pdf
from app.services import reset_services

_TOKEN = "test-local-auth-token"
_HEADERS = {"Authorization": f"Bearer {_TOKEN}"}


def _step(number: int, text: str | None) -> list[ChatMessage]:
    call = f"c{number}"
    return [
        ChatMessage(
            role="assistant",
            content=text,
            tool_calls=[ToolCall(id=call, name="run_command", arguments="{}")],
        ),
        ChatMessage(role="tool", content="output", tool_call_id=call, name="x"),
    ]


@pytest.fixture
def task(tmp_path, monkeypatch):
    """A client, and a session with two turns, the second done in three steps."""

    import app.config as config_module
    from app.main import app

    monkeypatch.setenv("DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("FLOW_AUTH_TOKEN", _TOKEN)
    monkeypatch.setattr(config_module, "config", config_module.load_config())
    reset_services()
    store = SessionStore(config_module.config.db_path)

    async def seed() -> str:
        session_id = await store.create_session("coding", title="Fix <the> tests")
        await store.append_many(
            session_id,
            [
                ChatMessage(role="user", content="What fails?"),
                ChatMessage(role="assistant", content="Two **tests**."),
                ChatMessage(role="user", content="Fix them"),
                *_step(1, "Looking."),
                *_step(2, None),
                ChatMessage(role="assistant", content="Both pass now."),
            ],
        )
        return session_id

    session_id = asyncio.run(seed())
    with TestClient(app, headers=_HEADERS) as client:
        yield client, f"/api/v1/sessions/{session_id}/export"
    reset_services()


def test_the_steps_of_one_answer_stand_under_one_heading(task):
    client, url = task

    text = client.get(url, params={"format": "md"}).text

    assert text.startswith("# Fix <the> tests\n\n## You\n\nWhat fails?\n\n## Flow\n")
    assert [line for line in text.splitlines() if line.startswith("## ")] == [
        "## You",
        "## Flow",
        "## You",
        "## Flow",
    ]
    answer = text.rpartition("## Flow")[2]
    assert answer.count("Used tool `run_command`") == 2
    assert answer.index("Looking.") < answer.index("Both pass now.")


def test_the_projects_checks_are_not_words_of_the_user():
    messages = [
        ChatMessage(role="user", content="Fix it"),
        ChatMessage(role="assistant", content="Done."),
        ChatMessage(role="user", content=feedback_message([], 1, 2)),
        ChatMessage(role="assistant", content="Now it passes."),
    ]
    path = [
        PathEntry(message, index + 1, index, 0, 1)
        for index, message in enumerate(messages)
    ]

    assert export_body(path, {}) == (
        "## You\n\nFix it\n\n## Flow\n\nDone.\n\nNow it passes.\n"
    )


def test_a_task_exports_as_word(task):
    client, url = task
    response = client.get(url, params={"format": "docx"})

    assert response.status_code == 200
    assert "wordprocessingml" in response.headers["content-type"]
    assert response.headers["content-disposition"] == "attachment"
    paragraphs = Document(io.BytesIO(response.content)).paragraphs
    texts = [paragraph.text for paragraph in paragraphs]
    # Its title once, as the document's own.
    assert texts.count("Fix <the> tests") == 1
    assert paragraphs[0].style is not None and paragraphs[0].style.name == "Title"
    assert "Both pass now." in texts


def test_a_task_exports_as_pdf_without_calling_it_research(task):
    client, url = task
    response = client.get(url, params={"format": "pdf"})

    assert response.headers["content-type"] == "application/pdf"
    words = PdfReader(io.BytesIO(response.content)).pages[0].extract_text()
    assert "Both pass now." in words and "Exported from Flow - 1" in words
    assert "research" not in words


def test_a_task_exports_as_html_that_runs_nothing(task):
    client, url = task
    response = client.get(url, params={"format": "html"})

    assert response.headers["content-type"].startswith("text/html")
    assert response.headers["content-disposition"] == "attachment"
    assert response.headers["x-content-type-options"] == "nosniff"
    assert "<h1>Fix &lt;the&gt; tests</h1>" in response.text
    assert response.text.count("<h1>") == 1
    assert "Two <strong>tests</strong>." in response.text


def _exported(path: list[PathEntry]) -> list[tuple[str, str]]:
    return [(block.kind, block.words) for block in export_blocks(path, {})]


def _entries(*messages: ChatMessage) -> list[PathEntry]:
    return [
        PathEntry(message, index + 1, index, 0, 1)
        for index, message in enumerate(messages)
    ]


def test_an_answer_stopped_in_a_code_block_does_not_take_in_the_rest():
    stopped = ChatMessage(
        role="assistant",
        content="Run this:\n```bash\npip install x",
        incomplete=True,
        tool_calls=[ToolCall(id="c1", name="run_command", arguments="{}")],
    )
    table = "| a | b |\n|---|---|\n| 1 | 2 |"
    path = _entries(
        ChatMessage(role="user", content="How?"),
        stopped,
        ChatMessage(role="user", content="And then?"),
        ChatMessage(role="assistant", content=table),
    )

    assert _exported(path) == [
        ("heading", "You"),
        ("typed", "How?"),
        ("heading", "Flow"),
        ("paragraph", "Run this:"),
        ("code", "pip install x"),
        ("quote", "Used tool `run_command`"),
        ("quote", "This answer was interrupted."),
        ("heading", "You"),
        ("typed", "And then?"),
        ("heading", "Flow"),
        ("table", "\na\nb\n1\n2"),
    ]


@pytest.mark.parametrize(
    ("written", "ending"),
    [
        ("```bash\npip install x", "\n```"),
        ("~~~~\n```\nx", "\n~~~~"),
        ("a\n  ```py\nx\n```\nand\n````\n```\ny", "\n````"),
        ("```py\nx\n```", ""),
        ("Use ```x``` here\n```y``` too", ""),
    ],
)
def test_an_exported_code_block_ends_with_its_answer(written: str, ending: str):
    """In Markdown too, one left open takes in the turns after it."""

    path = _entries(
        ChatMessage(role="user", content="How?"),
        ChatMessage(role="assistant", content=written, incomplete=True),
        ChatMessage(role="user", content="And then?"),
    )
    assert export_body(path, {}) == (
        f"## You\n\nHow?\n\n## Flow\n\n{written}{ending}\n\n"
        "> _This answer was interrupted._\n\n## You\n\nAnd then?\n"
    )


def test_what_the_user_typed_keeps_its_lines():
    text = "Dear Ana,\nplease send:\n  1 apple\n# note to self\n**not bold**"
    blocks = export_blocks(_entries(ChatMessage(role="user", content=text)), {})
    assert [(b.kind, b.text) for b in blocks] == [("heading", "You"), ("typed", text)]

    document = Document(io.BytesIO(render_docx("T", blocks)))
    assert document.paragraphs[-1].text == text
    assert document.paragraphs[-1].style.name == "Normal"
    page = markdown_to_html("T", blocks)
    assert f'<p class="typed">{text}</p>' in page and "<h1>note" not in page
    read = PdfReader(io.BytesIO(render_pdf("T", blocks))).pages[0].extract_text()
    lines = [line.replace("\u00a0", " ").rstrip() for line in read.splitlines()]
    assert [line for line in text.split("\n") if line not in lines] == []


def test_a_long_task_makes_a_word_file_in_reasonable_time():
    # Every paragraph read all that was written before it: a megabyte took 80 s.
    answer = "\n\n".join(f"- point {n}\n\nA short line." for n in range(1_500))
    blocks = export_blocks(_entries(ChatMessage(role="assistant", content=answer)), {})

    began = time.monotonic()
    made = render_docx("T", blocks)

    assert time.monotonic() - began < 10
    document = Document(io.BytesIO(made))
    assert len(document.paragraphs) == 3_002
    assert document.paragraphs[2].style.name == "List Bullet"


def test_an_unknown_task_or_format_is_refused(task):
    client, url = task

    assert client.get(url, params={"format": "exe"}).status_code == 422
    missing = "/api/v1/sessions/nope/export"
    assert client.get(missing, params={"format": "pdf"}).status_code == 404


def test_one_too_long_for_a_document_says_what_to_do(task, monkeypatch):
    client, url = task
    monkeypatch.setattr(api_chat, "MAX_DOCUMENT_BYTES", 10)

    refused = client.get(url, params={"format": "pdf"})

    assert refused.status_code == 413
    assert "Markdown" in refused.json()["detail"]["message"]
    assert client.get(url, params={"format": "md"}).status_code == 200
