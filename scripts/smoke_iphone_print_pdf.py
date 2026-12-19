"""Смоук генерации PDF из живой БД с диагностикой вёрстки A4."""
from pathlib import Path

from app.utils.iphone_print_pdf import (
    build_iphone_price_pdf_bytes,
    compute_pdf_layout,
    pdf_page_count,
)
from app.utils.iphone_print_price import (
    build_print_blocks,
    fetch_new_iphones,
    fetch_tradein_iphones,
)


def main() -> None:
    news = fetch_new_iphones()
    trades = fetch_tradein_iphones()
    blocks, tradein_rows = build_print_blocks(news, trades)
    plan = compute_pdf_layout(blocks, tradein_rows)
    m = plan.metrics

    total_rows = sum(len(g.rows) for b in blocks for g in b.groups)
    print(
        f"new_raw={len(news)} tradein_raw={len(trades)} "
        f"models={len(blocks)} matrix_rows={total_rows} tradein_rows={len(tradein_rows)}"
    )
    print(
        f"layout: pages={len(plan.pages)} fits_1p={plan.fits_single_page} "
        f"body={m.body_size}pt density={m.density} "
        f"left_h={plan.left_height_pt:.1f}/{m.avail_h:.1f}pt ({plan.left_height_pt / m.avail_h * 100:.0f}%) "
        f"right_h={plan.right_height_pt:.1f}/{m.avail_h:.1f}pt ({plan.right_height_pt / m.avail_h * 100:.0f}%)"
    )
    for i, page in enumerate(plan.pages, start=1):
        print(f"--- PAGE {i} LEFT: {[b.title for b in page.left_blocks]}")
        print(f"--- PAGE {i} RIGHT: {[b.title for b in page.right_blocks]} (+tradein={len(page.tradein_rows)})")

    pdf = build_iphone_price_pdf_bytes(news, trades)
    out = Path("/tmp/iphone_prices_test.pdf")
    out.write_bytes(pdf)
    print(f"pdf_bytes={len(pdf)} pages={pdf_page_count(pdf)} path={out}")


if __name__ == "__main__":
    main()
