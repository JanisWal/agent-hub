"""The project's code as a ZIP (exports.py): ask, ask how it goes, download. Only one's own projects."""
from fastapi import APIRouter, BackgroundTasks, Depends, Form, Request
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse

from .. import exports, projectzip, users
from ..deps import api_user, fail, ok

router = APIRouter()
PIECE_MAX = 16 * 1024 * 1024   # the page sends pieces of 8 MB; under the tunnel's limit per request


@router.post("/projects/{project_id}/export")
def export_request(project_id: int, task: str = Form(""), user: users.User = Depends(api_user)):
    """Ask for the main state (no `task`) or a task's branch; the answer names the request."""
    try:
        export_id = exports.request(user.id, project_id, int(task) if task.strip().isdigit() else None)
    except ValueError:
        return fail(404)
    return ok(id=export_id)


@router.get("/projects/{project_id}/export/{export_id}")
def export_state(project_id: int, export_id: int, user: users.User = Depends(api_user)):
    state = exports.state(user.id, project_id, export_id)
    return ok(state=state) if state else fail(404)


@router.get("/projects/{project_id}/export/{export_id}/download")
def export_download(project_id: int, export_id: int, user: users.User = Depends(api_user)):
    path = exports.path(user.id, project_id, export_id)
    if path is None:
        return fail(404)
    return FileResponse(path, media_type="application/zip", filename=f"code-{project_id}-{export_id}.zip")


# --- the whole project as one ZIP, and back (projectzip.py)
@router.get("/projects/{project_id}/project.zip")
def project_zip(project_id: int, export: int = 0, user: users.User = Depends(api_user)):
    """The whole project (not encrypted). With `export`: a ready request for the code (above), so the code is in it; else
    without code. The ZIP is made while it is sent."""
    code = exports.path(user.id, project_id, export) if export else None
    stream = projectzip.export_stream(user.id, project_id, code)
    name = projectzip.download_name(user.id, project_id)
    if stream is None or name is None:
        return fail(404)
    return StreamingResponse(stream, media_type="application/octet-stream", headers={
        "Content-Disposition": f"attachment; filename=\"{name}\"", "Cache-Control": "private, no-store"})


@router.post("/import/upload")
async def import_upload(request: Request, offset: int = 0, total: int = 0, user: users.User = Depends(api_user)):
    """The next piece of the ZIP to bring a project in (raw bytes): "more" or "done"; 409 with `reason` to start again."""
    piece = await request.body()
    if len(piece) > PIECE_MAX or offset < 0:
        return fail(413)
    try:
        return ok(state=projectzip.receive(user.id, offset, piece, total))
    except ValueError as problem:
        return JSONResponse({"ok": False, "reason": str(problem)}, status_code=409)


@router.post("/import/start")
def import_start(background: BackgroundTasks, user: users.User = Depends(api_user)):
    """The uploaded ZIP becomes a new project of the user (done in the background; ask `/import/{id}`)."""
    try:
        import_id = projectzip.begin(user.id)
    except projectzip.ImportError_ as problem:
        return JSONResponse({"ok": False, "reason": problem.code}, status_code=409)
    background.add_task(projectzip.run, import_id)
    return ok(id=import_id)


@router.get("/import/{import_id}")
def import_state(import_id: int, user: users.User = Depends(api_user)):
    found = projectzip.state(user.id, import_id)
    return fail(404) if found is None else ok(**found)
