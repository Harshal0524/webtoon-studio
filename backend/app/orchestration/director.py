import httpx

from pydantic import ValidationError
from app.agents.character import CharacterAgent

from pathlib import Path
from contextlib import asynccontextmanager

from langgraph.graph import StateGraph, START, END
from langgraph.types import interrupt
from langgraph.checkpoint.sqlite.aio import AsyncSqliteSaver

from app.orchestration.state import ProductionState
from app.agents.story import StoryAgent


PROJECT_ROOT = Path(__file__).resolve().parents[3]
STORAGE_DIR = PROJECT_ROOT / "storage" / "production"

story_agent = StoryAgent()
character_agent = CharacterAgent()

async def story_node(state: ProductionState) -> dict:

    images = [
        (
            source["filename"],
            Path(source["path"]).read_bytes(),
        )
        for source in state["sources"]
    ]

    result = await story_agent.run(images)

    return {
        "panels": [
            panel.model_dump(mode="json")
            for panel in result["panels"]
        ],
        "screenplay": result["screenplay"].model_dump(mode="json"),
        "status": "awaiting_review",
    }


def review_node(state: ProductionState) -> dict:

    approved = interrupt({
        "message": "Please review the generated screenplay.",
        "screenplay": state["screenplay"],
    })

    return {
        "approved": approved,
        "status": "approved" if approved else "rejected",
    }

async def character_node(state: ProductionState) -> dict:

    try:
        result = await character_agent.run(
            screenplay=state["screenplay"],
            panels=state["panels"],
        )

        bible = result.model_dump(mode="json")

        for index, character in enumerate(
            bible["characters"], start=1
        ):
            character["character_id"] = f"char_{index:03d}"

        return {
            "character_bible": bible,
            "status": "awaiting_character_review",
        }

    except (httpx.HTTPError, ValidationError) as exc:
        return {
            "status": "character_failed",
            "character_error": str(exc),
        }

def character_review_node(state: ProductionState) -> dict:

    approved = interrupt({
        "message": "Please review the character bible.",
        "character_bible": state["character_bible"],
    })

    return {
        "characters_approved": approved,
        "status": (
            "characters_approved"
            if approved
            else "characters_rejected"
        ),
    }

def build_graph(checkpointer):

    graph = StateGraph(ProductionState)

    graph.add_node("story", story_node)
    graph.add_node("review", review_node)
    graph.add_node("character", character_node)
    graph.add_node("character_review", character_review_node)

    graph.add_edge(START, "story")
    graph.add_edge("story", "review")

    graph.add_conditional_edges(
        "review",
        lambda state: (
            "character" if state.get("approved") else "end"
        ),
        {
            "character": "character",
            "end": END,
        },
    )

    graph.add_conditional_edges(
        "character",
        lambda state: (
            "end"
            if state["status"] == "character_failed"
            else "review"
        ),
        {
            "end": END,
            "review": "character_review",
        },
    )

    graph.add_edge("character_review", END)

    return graph.compile(checkpointer=checkpointer)

@asynccontextmanager
async def open_director():

    STORAGE_DIR.mkdir(parents=True, exist_ok=True)

    database_path = STORAGE_DIR / "checkpoints.sqlite"

    async with AsyncSqliteSaver.from_conn_string(
        str(database_path)
    ) as checkpointer:

        yield build_graph(checkpointer)