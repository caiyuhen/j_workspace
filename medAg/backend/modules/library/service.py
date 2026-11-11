from typing import Optional, List, Dict, Any
import csv
import io
import logging
import re
from sqlalchemy.orm import Session
from backend.database.models import LibraryFolder, LibraryTag, LibraryPaper

logger = logging.getLogger(__name__)


class LibraryService:

    _move_progress: Dict[str, Dict[str, Any]] = {}

    @staticmethod
    def rename_folder(db: Session, user_id: int, folder_id: int,
                     name: str, description: Optional[str] = None,
                     color: Optional[str] = None) -> Optional[Dict[str, Any]]:
        folder = (
            db.query(LibraryFolder)
            .filter(LibraryFolder.id == folder_id, LibraryFolder.user_id == user_id)
            .first()
        )
        if not folder:
            return None
        name = (name or "").strip()
        if not name:
            return None
        folder.name = name
        if description is not None:
            folder.description = description
        if color is not None:
            folder.color = color
        try:
            db.commit()
            db.refresh(folder)
        except Exception:
            db.rollback()
            raise
        paper_count = (
            db.query(LibraryPaper)
            .filter(LibraryPaper.folder_id == folder.id, LibraryPaper.user_id == user_id)
            .count()
        )
        return {
            "id": folder.id,
            "name": folder.name,
            "parent_id": folder.parent_id,
            "description": folder.description,
            "color": folder.color,
            "paper_count": paper_count,
            "created_at": folder.created_at.isoformat() if folder.created_at else None,
        }

    @staticmethod
    def list_folders(db: Session, user_id: int) -> List[Dict[str, Any]]:
        folders = (
            db.query(LibraryFolder)
            .filter(LibraryFolder.user_id == user_id)
            .order_by(LibraryFolder.parent_id.is_(None).desc(), LibraryFolder.name.asc())
            .all()
        )
        result = []
        for f in folders:
            paper_count = (
                db.query(LibraryPaper)
                .filter(LibraryPaper.folder_id == f.id, LibraryPaper.user_id == user_id)
                .count()
            )
            result.append({
                "id": f.id,
                "name": f.name,
                "parent_id": f.parent_id,
                "description": f.description,
                "color": f.color,
                "paper_count": paper_count,
                "created_at": f.created_at.isoformat() if f.created_at else None,
            })
        return result

    @staticmethod
    def create_folder(db: Session, user_id: int, name: str,
                      parent_id: Optional[int] = None,
                      description: Optional[str] = None,
                      color: Optional[str] = None) -> Dict[str, Any]:
        if parent_id is not None:
            parent = (
                db.query(LibraryFolder)
                .filter(LibraryFolder.id == parent_id, LibraryFolder.user_id == user_id)
                .first()
            )
            if not parent:
                parent_id = None
        folder = LibraryFolder(
            user_id=user_id,
            parent_id=parent_id,
            name=name,
            description=description,
            color=color,
        )
        db.add(folder)
        try:
            db.commit()
            db.refresh(folder)
        except Exception:
            db.rollback()
            raise
        return {
            "id": folder.id,
            "name": folder.name,
            "parent_id": folder.parent_id,
            "description": folder.description,
            "color": folder.color,
            "paper_count": 0,
            "created_at": folder.created_at.isoformat() if folder.created_at else None,
        }

    @staticmethod
    def delete_folder(db: Session, user_id: int, folder_id: int) -> bool:
        folder = (
            db.query(LibraryFolder)
            .filter(LibraryFolder.id == folder_id, LibraryFolder.user_id == user_id)
            .first()
        )
        if not folder:
            return False
        db.delete(folder)
        db.commit()
        return True

    @staticmethod
    def _collect_descendant_folder_ids(db: Session, user_id: int, folder_id: int) -> List[int]:
        stack = [folder_id]
        seen = set()
        while stack:
            cur = stack.pop()
            if cur in seen:
                continue
            seen.add(cur)
            children = (
                db.query(LibraryFolder.id)
                .filter(LibraryFolder.user_id == user_id, LibraryFolder.parent_id == cur)
                .all()
            )
            for (c_id,) in children:
                if c_id not in seen:
                    stack.append(c_id)
        return list(seen)

    @staticmethod
    def list_papers(db: Session, user_id: int,
                    folder_id: Optional[int] = None,
                    tag: Optional[str] = None,
                    keyword: Optional[str] = None,
                    include_children: bool = True) -> List[Dict[str, Any]]:
        q = db.query(LibraryPaper).filter(LibraryPaper.user_id == user_id)
        if folder_id is not None:
            if folder_id == 0:
                q = q.filter(LibraryPaper.folder_id.is_(None))
            else:
                if include_children:
                    descendant_ids = LibraryService._collect_descendant_folder_ids(db, user_id, folder_id)
                    if descendant_ids:
                        q = q.filter(LibraryPaper.folder_id.in_(descendant_ids))
                    else:
                        q = q.filter(LibraryPaper.folder_id == folder_id)
                else:
                    q = q.filter(LibraryPaper.folder_id == folder_id)
        if keyword:
            kw = f"%{keyword}%"
            q = q.filter(
                (LibraryPaper.title.ilike(kw))
                | (LibraryPaper.doi.ilike(kw))
                | (LibraryPaper.journal.ilike(kw))
                | (LibraryPaper.abstract.ilike(kw))
            )
        papers = q.order_by(LibraryPaper.created_at.desc()).all()
        result = []
        for p in papers:
            if tag:
                tags_json = p.tags_json or []
                if tag not in tags_json:
                    continue
            result.append({
                "id": p.id,
                "folder_id": p.folder_id,
                "paper_id": p.paper_id,
                "literature_id": p.literature_id,
                "doi": p.doi,
                "title": p.title,
                "journal": p.journal,
                "year": p.year,
                "abstract": p.abstract,
                "tags": p.tags_json or [],
                "meta": p.meta or {},
                "created_at": p.created_at.isoformat() if p.created_at else None,
            })
        return result

    @staticmethod
    def toggle_paper(db: Session, user_id: int, paper_dict: Dict[str, Any],
                     folder_id: Optional[int] = None,
                     tags: Optional[List[str]] = None) -> Dict[str, Any]:
        doi = (paper_dict.get("doi") or paper_dict.get("pmid") or "").strip() or None
        title = (paper_dict.get("title") or "").strip() or None

        existing = None
        if doi:
            existing = (
                db.query(LibraryPaper)
                .filter(LibraryPaper.user_id == user_id, LibraryPaper.doi == doi)
                .first()
            )
        if existing is None and title:
            existing = (
                db.query(LibraryPaper)
                .filter(LibraryPaper.user_id == user_id, LibraryPaper.title == title)
                .first()
            )

        if existing:
            db.delete(existing)
            db.commit()
            return {"action": "removed", "id": existing.id}

        paper = LibraryPaper(
            user_id=user_id,
            folder_id=folder_id,
            paper_id=paper_dict.get("paper_id"),
            literature_id=paper_dict.get("literature_id"),
            doi=doi,
            title=title,
            journal=paper_dict.get("journal") or paper_dict.get("source"),
            year=paper_dict.get("year") or paper_dict.get("publish_date"),
            abstract=paper_dict.get("abstract") or paper_dict.get("summary"),
            tags_json=tags or [],
            meta=paper_dict,
        )
        if isinstance(paper.year, str):
            try:
                paper.year = int(paper.year[:4])
            except (ValueError, TypeError):
                paper.year = None
        db.add(paper)
        try:
            db.commit()
            db.refresh(paper)
        except Exception:
            db.rollback()
            raise
        return {
            "action": "added",
            "id": paper.id,
            "paper": {
                "id": paper.id,
                "folder_id": paper.folder_id,
                "doi": paper.doi,
                "title": paper.title,
                "journal": paper.journal,
                "year": paper.year,
                "abstract": paper.abstract,
                "tags": paper.tags_json or [],
                "created_at": paper.created_at.isoformat() if paper.created_at else None,
            },
        }

    @staticmethod
    def remove_paper(db: Session, user_id: int, library_paper_id: int) -> bool:
        paper = (
            db.query(LibraryPaper)
            .filter(LibraryPaper.id == library_paper_id, LibraryPaper.user_id == user_id)
            .first()
        )
        if not paper:
            return False
        db.delete(paper)
        db.commit()
        return True

    @staticmethod
    def move_papers(db: Session, user_id: int, ids: List[int],
                    target_folder_id: Optional[int],
                    job_id: Optional[str] = None) -> Any:
        import uuid as _uid
        import time as _t

        jid = str(job_id) if job_id else _uid.uuid4().hex[:10]

        if target_folder_id is not None and target_folder_id != 0:
            target = (
                db.query(LibraryFolder)
                .filter(LibraryFolder.id == target_folder_id, LibraryFolder.user_id == user_id)
                .first()
            )
            if not target:
                bucket = LibraryService._move_progress.setdefault(jid, {
                    "job_id": jid,
                    "created_at": _t.monotonic(),
                    "total": 0,
                    "completed_ids": set(),
                    "failed_ids": set(),
                    "moved_count": 0,
                    "target_folder_id": target_folder_id,
                    "status": "error",
                    "error": "target_folder_invalid",
                })
                bucket["finished_at"] = _t.monotonic()
                return {"job_id": jid, "moved": 0, "total": 0,
                        "completed_ids": [], "status": "error",
                        "error": "target_folder_invalid"}

        folder_val = None if (target_folder_id is None or target_folder_id == 0) else target_folder_id

        bucket = LibraryService._move_progress.setdefault(jid, {
            "job_id": jid,
            "created_at": _t.monotonic(),
            "total": len(ids or []),
            "completed_ids": set(),
            "failed_ids": set(),
            "moved_count": 0,
            "target_folder_id": folder_val,
            "status": "running",
        })
        completed_already: set = bucket.setdefault("completed_ids", set())
        failed_already: set = bucket.setdefault("failed_ids", set())
        bucket["target_folder_id"] = folder_val
        bucket["status"] = "running"

        safe_ids: List[int] = []
        for _x in (ids or []):
            try:
                safe_ids.append(int(_x))
            except (TypeError, ValueError):
                continue

        bucket["total"] = max(bucket.get("total", 0), len(safe_ids))

        q = (
            db.query(LibraryPaper)
            .filter(LibraryPaper.user_id == user_id, LibraryPaper.id.in_(safe_ids))
        )
        papers = q.all()
        count = 0
        moved_now_ids: List[int] = []
        committed = False
        try:
            for p in papers:
                if p.id in completed_already:
                    continue
                try:
                    p.folder_id = folder_val
                    completed_already.add(p.id)
                    moved_now_ids.append(p.id)
                    count += 1
                except Exception:
                    failed_already.add(p.id)
                    continue
            if count > 0:
                try:
                    db.commit()
                    committed = True
                except Exception:
                    db.rollback()
                    for _pid in moved_now_ids:
                        completed_already.discard(_pid)
                        failed_already.add(_pid)
                    count = 0
                    raise
            bucket["moved_count"] = bucket.get("moved_count", 0) + count
            bucket["status"] = "completed" if len(failed_already) == 0 else "partial"
        finally:
            if not committed:
                try:
                    db.rollback()
                except Exception:
                    pass
            bucket["finished_at"] = _t.monotonic()

        return {
            "job_id": jid,
            "moved": count,
            "total": bucket.get("total", 0),
            "completed_ids": sorted(completed_already),
            "failed_ids": sorted(failed_already),
            "status": bucket.get("status", "unknown"),
            "target_folder_id": folder_val,
        }

    @staticmethod
    def _bibtex_escape(text: Any) -> str:
        s = "" if text is None else str(text)
        return s.replace("{", "\\{").replace("}", "\\}").replace("&", "\\&")

    @staticmethod
    def export_papers(papers: List[Dict[str, Any]], fmt: str) -> Dict[str, Any]:
        fmt = (fmt or "md").lower()
        if not papers:
            body = "" if fmt != "md" else "_（当前文献库中暂无记录）_"
            return {"format": fmt, "filename": f"library_export.{fmt}", "content": body, "count": 0}

        safe_name0 = re.sub(r"[^0-9A-Za-z_\-]+", "_", (papers[0].get("journal") or "library")[:16]) or "library"

        if fmt == "md":
            lines: List[str] = []
            lines.append("<!-- charset=UTF-8 -->")
            lines.append(f"# 我的文献库导出（共 {len(papers)} 篇）\n")
            for i, p in enumerate(papers, 1):
                authors_val = (p.get("meta") or {}).get("authors") if isinstance(p.get("meta"), dict) else None
                authors_str = (", ".join(a for a in (authors_val or []) if isinstance(a, str))) if isinstance(authors_val, list) else str((p.get("meta") or {}).get("authors") or "")
                title = p.get("title") or "未命名论文"
                journal = p.get("journal") or ""
                year = p.get("year") or ""
                doi = p.get("doi") or ""
                tags = p.get("tags") or []
                abstract = (p.get("abstract") or "")
                lines.append(f"## {i}. {title}")
                meta_bits = []
                if authors_str: meta_bits.append(authors_str)
                if journal: meta_bits.append(f"_{journal}_")
                if year: meta_bits.append(str(year))
                if meta_bits: lines.append("\n*" + " · ".join(meta_bits) + "*\n")
                if doi: lines.append(f"\nDOI: [{doi}](https://doi.org/{doi})")
                if tags: lines.append("\n标签: " + ", ".join(f"`{t}`" for t in tags if str(t).strip()))
                if abstract:
                    snippet = abstract[:480] + ("…" if len(abstract) > 480 else "")
                    lines.append("\n> " + snippet.replace("\n", "\n> "))
                lines.append("")
            content = "\n".join(lines)
            filename = f"{safe_name0}_library_{len(papers)}.md"
        elif fmt == "csv":
            buf = io.StringIO()
            fieldnames = ["id", "title", "authors", "year", "journal", "doi", "tags", "folder_id", "abstract"]
            writer = csv.DictWriter(buf, fieldnames=fieldnames, extrasaction="ignore")
            writer.writeheader()
            for p in papers:
                meta = p.get("meta") if isinstance(p.get("meta"), dict) else {}
                authors_val = meta.get("authors")
                if isinstance(authors_val, list):
                    authors_str = ", ".join(a for a in authors_val if isinstance(a, str))
                else:
                    authors_str = str(authors_val or "")
                tags_val = p.get("tags") or []
                writer.writerow({
                    "id": p.get("id") or "",
                    "title": p.get("title") or "",
                    "authors": authors_str,
                    "year": p.get("year") or "",
                    "journal": p.get("journal") or "",
                    "doi": p.get("doi") or "",
                    "tags": "; ".join(str(t) for t in tags_val if str(t).strip()),
                    "folder_id": p.get("folder_id") or "",
                    "abstract": (p.get("abstract") or "")[:2000],
                })
            content = "\ufeff" + buf.getvalue()
            filename = f"{safe_name0}_library_{len(papers)}.csv"
        elif fmt == "bibtex":
            entries: List[str] = []
            seen_keys: set = set()
            header_lines = [
                "% This file was generated by medAg Library Exporter",
                "% Encoding: UTF-8",
                f"% Entries: {len(papers)}",
                "",
            ]
            for i, p in enumerate(papers, 1):
                meta = p.get("meta") if isinstance(p.get("meta"), dict) else {}
                authors_val = meta.get("authors")
                if isinstance(authors_val, list):
                    authors_str = " and ".join(a for a in authors_val if isinstance(a, str))
                else:
                    authors_str = str(authors_val or "")
                first_author_last = ""
                if authors_str:
                    first = authors_str.split(" and ")[0].strip()
                    m = re.search(r"^([A-Za-z\u4e00-\u9fff]+)", first)
                    if m: first_author_last = m.group(1)
                year_str = str(p.get("year") or "")
                title_str = p.get("title") or "Untitled"
                word = ""
                m2 = re.search(r"[A-Za-z]{3,}", title_str)
                if m2: word = m2.group(0).lower()
                base_key = (first_author_last or "ref") + (year_str or str(i)) + (word or str(i))
                key = re.sub(r"[^0-9A-Za-z_]+", "", base_key) or f"ref{i}"
                dedup_key = key
                n = 2
                while dedup_key in seen_keys:
                    dedup_key = f"{key}_{n}"
                    n += 1
                seen_keys.add(dedup_key)
                doi = p.get("doi") or ""
                journal = p.get("journal") or ""
                tags_val = p.get("tags") or []
                lines = [f"@article{{{dedup_key},"]
                lines.append(f"  title     = {{{LibraryService._bibtex_escape(title_str)}}},")
                if authors_str: lines.append(f"  author    = {{{LibraryService._bibtex_escape(authors_str)}}},")
                if journal: lines.append(f"  journal   = {{{LibraryService._bibtex_escape(journal)}}},")
                if year_str: lines.append(f"  year      = {{{year_str}}},")
                if doi: lines.append(f"  doi       = {{{LibraryService._bibtex_escape(doi)}}},")
                if tags_val:
                    lines.append(f"  keywords  = {{{LibraryService._bibtex_escape(', '.join(str(t) for t in tags_val if str(t).strip()))}}},")
                abstract = (p.get("abstract") or "")
                if abstract: lines.append(f"  abstract  = {{{LibraryService._bibtex_escape(abstract[:2000])}}},")
                if p.get("folder_id"): lines.append(f"  note      = {{folder_id:{p['folder_id']}}},")
                lines.append("}")
                entries.append("\n".join(lines))
            content = "\n".join(header_lines) + ("\n\n".join(entries) + ("\n" if entries else ""))
            filename = f"{safe_name0}_library_{len(papers)}.bib"
        elif fmt == "endnote":
            lines = ["%Z UTF-8", ""]
            for p in papers:
                meta = p.get("meta") if isinstance(p.get("meta"), dict) else {}
                authors_val = meta.get("authors")
                if isinstance(authors_val, list):
                    authors_list = [a for a in authors_val if isinstance(a, str)]
                else:
                    authors_list = [s for s in str(authors_val or "").replace(";", ",").split(",") if s.strip()]
                lines.append("%0 Journal Article")
                for a in authors_list: lines.append("%A " + a.rstrip("."))
                year = p.get("year")
                if year: lines.append("%D " + str(year))
                title = p.get("title")
                if title: lines.append("%T " + str(title))
                journal = p.get("journal")
                if journal: lines.append("%J " + str(journal))
                doi = p.get("doi")
                if doi: lines.append("%R " + str(doi))
                tags_val = p.get("tags") or []
                if tags_val: lines.append("%K " + ", ".join(str(t) for t in tags_val if str(t).strip()))
                abstract = p.get("abstract")
                if abstract: lines.append("%X " + str(abstract)[:4000])
                lines.append("")
            content = "\n".join(lines)
            filename = f"{safe_name0}_library_{len(papers)}.enw"
        else:
            raise ValueError(f"不支持的导出格式: {fmt}. 支持 md/csv/bibtex/endnote")

        return {
            "format": fmt,
            "filename": filename,
            "content": content,
            "count": len(papers),
        }
