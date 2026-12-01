"""Linha de comando do conteúdo de Provas.

    python -m app.provas.cli sisu [--year 2025]
    python -m app.provas.cli enem [--years 2009-2023] [--no-images]
    python -m app.provas.cli classify-sample [--limit 10]
    python -m app.provas.cli classify-batch [--limit N] [--years 2019-2023]
    python -m app.provas.cli classify-collect BATCH_ID
    python -m app.provas.cli stats

No servidor: docker compose run --rm --entrypoint python server -m app.provas.cli ...
"""

from __future__ import annotations

import argparse
import logging
import sys

from sqlalchemy import func, select

from app.db import SessionLocal
from app.models import ExamQuestion, SisuCourse
from app.provas import classify, importers, service


def _years(text: str | None) -> list[int] | None:
    if not text:
        return None
    if "-" in text:
        a, b = text.split("-", 1)
        return list(range(int(a), int(b) + 1))
    return [int(y) for y in text.split(",")]


def main(argv: list[str] | None = None) -> int:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    parser = argparse.ArgumentParser(prog="provas")
    sub = parser.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("sisu")
    p.add_argument("--year", type=int, default=2025)
    p = sub.add_parser("enem")
    p.add_argument("--years", default="2009-2023")
    p.add_argument("--no-images", action="store_true")
    p = sub.add_parser("classify-sample")
    p.add_argument("--limit", type=int, default=10)
    p.add_argument("--years")
    p = sub.add_parser("classify-batch")
    p.add_argument("--limit", type=int)
    p.add_argument("--years")
    p = sub.add_parser("classify-collect")
    p.add_argument("batch_id")
    p = sub.add_parser("import-prepared")
    p.add_argument("path", help="JSON com uma lista de questões já montadas")
    p = sub.add_parser("classify-apply")
    p.add_argument("path", help="JSON com {results: [...]} ou pasta com vários")
    sub.add_parser("stats")
    args = parser.parse_args(argv)

    with SessionLocal() as session:
        if args.cmd == "sisu":
            n = importers.import_sisu(session, args.year)
            extra = importers.import_extra(session)
            session.commit()
            print(f"{n} cursos do Sisu {args.year} e {extra} com vestibular próprio")
        elif args.cmd == "enem":
            done = importers.import_enem(session, _years(args.years), images=not args.no_images)
            print(done)
        elif args.cmd == "classify-sample":
            qs = classify.pending(session, limit=args.limit, years=_years(args.years))
            print(classify.classify_now(session, qs))
            service.clear_profile_cache()
        elif args.cmd == "classify-batch":
            qs = classify.pending(session, limit=args.limit, years=_years(args.years))
            if not qs:
                print("nada a classificar")
                return 0
            print(f"lote enviado: {classify.submit_batch(qs)} ({len(qs)} questões)")
        elif args.cmd == "classify-collect":
            stats = classify.collect_batch(session, args.batch_id)
            print("ainda processando" if stats is None else stats)
        elif args.cmd == "import-prepared":
            import json

            rows = json.loads(open(args.path, encoding="utf-8").read())
            n = importers.import_prepared(session, rows)
            session.commit()
            print(f"{n} questões gravadas")
            service.clear_profile_cache()
        elif args.cmd == "classify-apply":
            print(classify.apply_file(session, args.path))
            service.clear_profile_cache()
        elif args.cmd == "stats":
            total = session.execute(select(func.count()).select_from(ExamQuestion)).scalar_one()
            done = session.execute(
                select(func.count()).where(ExamQuestion.classified_at.is_not(None))
            ).scalar_one()
            off = session.execute(
                select(func.count()).where(ExamQuestion.active.is_(False))
            ).scalar_one()
            courses = session.execute(select(func.count()).select_from(SisuCourse)).scalar_one()
            print(f"questões {total} · classificadas {done} · inativas {off} · cursos {courses}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
