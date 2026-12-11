"""Strategy comparison page (flag `features.strategy_comparison`)."""

from __future__ import annotations

from pathlib import Path

from fastapi import Depends, HTTPException, Request

from factory.web.deps import Ctx, get_ctx
from factory.web.routes import guarded
from factory.web.templating import templates
from factory.web.views_compare import STRATEGIES, load

router = guarded()


@router.get("/compare")
def compare(request: Request, file: str | None = None, ctx: Ctx = Depends(get_ctx)):
    if not ctx.features.strategy_comparison:
        raise HTTPException(404, "The strategy comparison page is turned off "
                                 "(features.strategy_comparison).")
    folder = Path(ctx.settings.factory_data_dir) / "benchmarks"
    comparison = load(folder, file)
    return templates.TemplateResponse(request, "compare.html", {
        "c": comparison, "strategies": STRATEGIES}, status_code=404 if file and
        comparison.error and comparison.selected is None else 200)
