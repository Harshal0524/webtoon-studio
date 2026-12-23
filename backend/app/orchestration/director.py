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


def build_graph(checkpointer):

    graph = StateGraph(ProductionState)

    graph.add_node("story", story_node)
    graph.add_node("review", review_node)

    graph.add_edge(START, "story")
    graph.add_edge("story", "review")
    graph.add_edge("review", END)

    return graph.compile(checkpointer=checkpointer)


@asynccontextmanager
async def open_director():

    STORAGE_DIR.mkdir(parents=True, exist_ok=True)

    database_path = STORAGE_DIR / "checkpoints.sqlite"

    async with AsyncSqliteSaver.from_conn_string(
        str(database_path)
    ) as checkpointer:

        yield build_graph(checkpointer)