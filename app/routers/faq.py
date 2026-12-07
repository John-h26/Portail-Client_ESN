"""FAQ client."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request

from ..db import get_db
from ..schemas import FaqCreateIn, FaqUpdateIn
from ..security import audit, get_current_user, require_admin

router = APIRouter(prefix="/faq", tags=["FAQ"])


@router.get("", summary="Consulter la FAQ (filtres catégorie / recherche)")
def list_faq(category: str | None = None, search: str | None = None,
             user=Depends(get_current_user), conn=Depends(get_db)):
    conditions = ["is_active"]
    params: dict = {}
    if category and category != "Tous":
        conditions.append("category = %(category)s")
        params["category"] = category
    if search:
        conditions.append("(question ILIKE %(q)s OR answer ILIKE %(q)s)")
        params["q"] = f"%{search.strip()}%"
    with conn.cursor() as cur:
        cur.execute(
            f"SELECT id::text, category, question, answer, position FROM faq_entries "
            f"WHERE {' AND '.join(conditions)} ORDER BY position, question",
            params,
        )
        items = cur.fetchall()
        cur.execute("SELECT DISTINCT category FROM faq_entries WHERE is_active ORDER BY category")
        categories = [r["category"] for r in cur.fetchall()]
    return {"items": items, "categories": categories}


@router.post("", summary="Créer une entrée FAQ (Admin ESN)", status_code=201)
def create_faq(payload: FaqCreateIn, request: Request, user=Depends(get_current_user), conn=Depends(get_db)):
    require_admin(user)
    with conn.cursor() as cur:
        cur.execute(
            "INSERT INTO faq_entries (category, question, answer, position, is_active) "
            "VALUES (%s,%s,%s,%s,%s) RETURNING id::text",
            (payload.category, payload.question, payload.answer, payload.position, payload.is_active),
        )
        new_id = cur.fetchone()["id"]
    audit(conn, action="faq.create", user=user, resource_type="faq", resource_id=new_id, request=request)
    return {"id": new_id}


@router.patch("/{faq_id}", summary="Modifier une entrée FAQ (Admin ESN)")
def update_faq(faq_id: str, payload: FaqUpdateIn, request: Request,
               user=Depends(get_current_user), conn=Depends(get_db)):
    require_admin(user)
    data = payload.model_dump(exclude_unset=True)
    if not data:
        return {"ok": True}
    with conn.cursor() as cur:
        set_clause = ", ".join(f"{k} = %s" for k in data)
        cur.execute(f"UPDATE faq_entries SET {set_clause} WHERE id = %s RETURNING id", (*data.values(), faq_id))
        if not cur.fetchone():
            raise HTTPException(status_code=404, detail="Entrée FAQ introuvable.")
    audit(conn, action="faq.update", user=user, resource_type="faq", resource_id=faq_id, request=request)
    return {"ok": True}
