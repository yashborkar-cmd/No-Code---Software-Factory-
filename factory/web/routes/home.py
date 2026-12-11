"""Projects home and the Add project form."""

from __future__ import annotations

from fastapi import Depends, Request
from fastapi.responses import RedirectResponse

from factory.web.deps import Ctx, get_ctx
from factory.web.routes import guarded
from factory.web.services import add_project
from factory.web.templating import templates
from factory.web.views_home import project_rows

router = guarded()


def _render(request: Request, ctx: Ctx, form: dict, errors: dict, status: int = 200):
    return templates.TemplateResponse(
        request, "home.html", {"rows": project_rows(ctx), "form": form, "errors": errors,
                               "show_form": bool(errors)}, status_code=status)


@router.get("/")
def home(request: Request, ctx: Ctx = Depends(get_ctx)):
    return _render(request, ctx, {"source_kind": "new"}, {})


@router.post("/projects")
async def create_project(request: Request, ctx: Ctx = Depends(get_ctx)):
    form = {k: str(v) for k, v in (await request.form()).items()}
    outcome = add_project(ctx, form)
    if outcome.project is None:
        return _render(request, ctx, form, outcome.errors, status=422)
    return RedirectResponse(f"/projects/{outcome.project.id}", status_code=303)
