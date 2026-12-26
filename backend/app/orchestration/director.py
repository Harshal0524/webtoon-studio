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

from app.agents.art import ArtAgent
from app.services.character_assets import publish_approved
from app.services.gpu_scheduler import GPUUnavailable

from app.agents.storyboard import StoryboardAgent

from app.agents.keyframe import KeyframeAgent

PROJECT_ROOT = Path(__file__).resolve().parents[3]
STORAGE_DIR = PROJECT_ROOT / "storage" / "production"
CHARACTER_LIBRARY = PROJECT_ROOT / "storage" / "characters_2d"

story_agent = StoryAgent()
character_agent = CharacterAgent()
art_agent = ArtAgent()
storyboard_agent = StoryboardAgent()
keyframe_agent = KeyframeAgent()

async def storyboard_node(state: ProductionState) -> dict:

    try:
        result = await storyboard_agent.run(
            screenplay=state["screenplay"],
            character_bible=state["character_bible"],
        )

        return {
            "storyboard": result,
            "status": "awaiting_storyboard_review",
        }

    except (
        httpx.HTTPError,
        GPUUnavailable,
        ValidationError,
        ValueError,
    ) as exc:

        return {
            "status": "storyboard_failed",
            "storyboard_error": str(exc),
        }

def storyboard_review_node(state: ProductionState) -> dict:

    approved = interrupt({
        "message": "Please review the cinematic storyboard.",
        "storyboard": state["storyboard"],
    })

    return {
        "storyboard_approved": approved,
        "status": (
            "storyboard_approved"
            if approved
            else "storyboard_rejected"
        ),
    }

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
    decision = interrupt({
        "message": "Please review the character bible and optional approved designs.",
        "character_bible": state["character_bible"],
    })
    # Existing checkpoints and older clients still resume with a boolean.
    approved = decision.get("approved", False) if isinstance(decision, dict) else decision
    result = {"characters_approved": approved,
              "status": "characters_approved" if approved else "characters_rejected"}
    if approved and isinstance(decision, dict):
        result["character_bible"] = decision["character_bible"]
    return result

async def art_node(state: ProductionState) -> dict:

    try:
        run_id = state["run_id"]

        bible = await art_agent.run(
            character_bible=state["character_bible"],
            run_id=run_id,
            run_directory=STORAGE_DIR / run_id,
            series=state.get("series", ""),
            library=CHARACTER_LIBRARY,
        )

        return {
            "character_bible": bible,
            "status": "awaiting_art_review",
        }

    except (
        httpx.HTTPError,
        GPUUnavailable,
        RuntimeError,
        TimeoutError,
        OSError,
        ValueError,
    ) as exc:

        return {
            "status": "art_failed",
            "art_error": str(exc),
        }

def art_review_node(state: ProductionState) -> dict:

    approved = interrupt({
        "message": "Please review the generated character artwork.",
        "character_bible": state["character_bible"],
    })

    warning = None
    if approved:
        try:
            publish_approved(CHARACTER_LIBRARY, state.get("series", ""), state["run_id"],
                             STORAGE_DIR / state["run_id"], state["character_bible"])
        except (OSError, ValueError, TypeError) as exc:
            warning = f"Approved artwork remains available in this run; library save failed: {exc}"

    return {
        "asset_warning": warning,
        "art_approved": approved,
        "status": (
            "art_approved"
            if approved
            else "art_rejected"
        ),
    }

async def keyframe_node(state: ProductionState) -> dict:

    try:
        run_id = state["run_id"]

        storyboard = await keyframe_agent.run(
            storyboard=state["storyboard"],
            character_bible=state["character_bible"],
            run_id=run_id,
            run_directory=STORAGE_DIR / run_id,
        )

        return {
            "storyboard": storyboard,
            "status": "awaiting_keyframe_review",
        }

    except (
        httpx.HTTPError,
        GPUUnavailable,
        RuntimeError,
        TimeoutError,
        OSError,
        ValueError,
    ) as exc:

        return {
            "status": "keyframe_failed",
            "keyframe_error": str(exc),
        }

def keyframe_review_node(state: ProductionState) -> dict:

    approved = interrupt({
        "message": "Please review the generated keyframes.",
        "storyboard": state["storyboard"],
    })

    return {
        "keyframes_approved": approved,
        "status": (
            "keyframes_approved"
            if approved
            else "keyframes_rejected"
        ),
    }

def media_retry_node(state: ProductionState, stage: str) -> dict:
    retry = interrupt({"message": f"{stage} generation failed. Retry or stop?",
                       "error": state.get(f"{stage}_error")})
    if retry:
        return {"status": f"retrying_{stage}", f"{stage}_error": None}
    return {"status": f"{stage}_cancelled"}


def build_graph(checkpointer):

    graph = StateGraph(ProductionState)

    graph.add_node("story", story_node)
    graph.add_node("review", review_node)

    graph.add_node("character", character_node)
    graph.add_node("character_review", character_review_node)

    graph.add_node("art", art_node)
    graph.add_node("art_review", art_review_node)
    graph.add_node("art_retry", lambda state: media_retry_node(state, "art"))

    graph.add_edge(START, "story")
    graph.add_edge("story", "review")

    graph.add_node("storyboard", storyboard_node)
    graph.add_node("storyboard_review", storyboard_review_node)

    graph.add_node("keyframe", keyframe_node)
    graph.add_node("keyframe_review", keyframe_review_node)
    graph.add_node("keyframe_retry", lambda state: media_retry_node(state, "keyframe"))

    # Screenplay approval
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

    # Character generation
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

    # Character approval
    graph.add_conditional_edges(
        "character_review",
        lambda state: (
            "art"
            if state.get("characters_approved")
            else "end"
        ),
        {
            "art": "art",
            "end": END,
        },
    )

    # Artwork generation
    graph.add_conditional_edges(
        "art",
        lambda state: (
            "retry" if state["status"] == "art_failed" else "review"
        ),
        {"retry": "art_retry", "review": "art_review"},
    )
    graph.add_conditional_edges("art_retry", lambda state: "art" if state["status"] == "retrying_art" else "end",
                                {"art": "art", "end": END})

    graph.add_conditional_edges(
        "art_review",
        lambda state: (
            "storyboard"
            if state.get("art_approved")
            else "end"
        ),
        {
            "storyboard": "storyboard",
            "end": END,
        },
    )

    graph.add_conditional_edges(
        "storyboard",
        lambda state: (
            "end"
            if state["status"] == "storyboard_failed"
            else "review"
        ),
        {
            "end": END,
            "review": "storyboard_review",
        },
    )

    graph.add_conditional_edges(
        "storyboard_review",
        lambda state: (
            "keyframe"
            if state.get("storyboard_approved")
            else "end"
        ),
        {
            "keyframe": "keyframe",
            "end": END,
        },
    )

    graph.add_conditional_edges(
        "keyframe",
        lambda state: (
            "retry" if state["status"] == "keyframe_failed" else "review"
        ),
        {"retry": "keyframe_retry", "review": "keyframe_review"},
    )
    graph.add_conditional_edges("keyframe_retry", lambda state: "keyframe" if state["status"] == "retrying_keyframe" else "end",
                                {"keyframe": "keyframe", "end": END})

    graph.add_edge("keyframe_review", END)

    return graph.compile(checkpointer=checkpointer)

@asynccontextmanager
async def open_director():

    STORAGE_DIR.mkdir(parents=True, exist_ok=True)

    database_path = STORAGE_DIR / "checkpoints.sqlite"

    async with AsyncSqliteSaver.from_conn_string(
        str(database_path)
    ) as checkpointer:

        yield build_graph(checkpointer)