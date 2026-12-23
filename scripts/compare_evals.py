"""Compare normalized evaluation reports without launching an agent."""

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def main(argv=None):
    from evals.harbor.results import (
        controlled_document,
        markdown,
        read_json,
        reprice_attempt,
        validate_prices,
        write_json,
    )

    parser = argparse.ArgumentParser(description="核对实验条件，生成逐任务评估对照；不会调用模型")
    parser.add_argument("results", type=Path, nargs="+")
    parser.add_argument("--output", type=Path, required=True, help="Markdown 输出路径")
    parser.add_argument("--prices", type=Path, help="用明确的共同价格快照重算费用，不改原始文件")
    args = parser.parse_args(argv)
    try:
        documents = []
        for path in args.results:
            data = read_json(path)
            if "rows" in data:
                data = controlled_document(data, path)
            documents.append(data)
        repricing = read_json(args.prices) if args.prices else None
        if args.prices:
            validate_prices(repricing)
        for doc in documents:
            if repricing is not None:
                doc["manifest"]["prices"] = repricing
            prices = doc["manifest"].get("prices")
            for row in doc["attempts"]:
                if repricing is not None or (
                    prices and row.get("cost_source") in {"price_snapshot", "uniform_price_snapshot"}
                ):
                    reprice_attempt(row, doc["manifest"], prices)
        text, summaries = markdown(documents)
    except (ValueError, KeyError) as exc:
        parser.error(str(exc))
    md_output = args.output.with_suffix(".md") if args.output.suffix.lower() == ".json" else args.output
    json_output = args.output if args.output.suffix.lower() == ".json" else args.output.with_suffix(".json")
    md_output.parent.mkdir(parents=True, exist_ok=True)
    md_output.write_text(text, encoding="utf-8")
    write_json(
        json_output,
        {"sources": [str(p.resolve()) for p in args.results], "summary": summaries, "repricing": repricing},
    )


if __name__ == "__main__":
    main()
