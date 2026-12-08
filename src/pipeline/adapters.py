"""Thin adapters from StageContext to module APIs."""

from .config import PipelineError, StageContext


def cleaner(context: StageContext):
    try:
        from src.cleaner.pipeline import run_pipeline
    except ModuleNotFoundError as exc:
        if exc.name in ("src.cleaner", "src.cleaner.pipeline"):
            raise PipelineError("src.cleaner.pipeline is missing.") from exc
        raise

    return run_pipeline(
        input_path=context.paths["raw"],
        output_path=context.paths["clean"],
        **context.options,
    )
