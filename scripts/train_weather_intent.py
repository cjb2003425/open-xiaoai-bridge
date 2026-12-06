"""用 MASSIVE 1.1 中文训练集生成本地天气分类器权重。"""

import argparse
import json
from pathlib import Path
import re
import tarfile

from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.linear_model import LogisticRegression


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()

    with tarfile.open(args.archive) as archive:
        entry, = [item for item in archive.getmembers() if item.name.endswith("/zh-CN.jsonl")]
        examples = [json.loads(line) for line in archive.extractfile(entry)]
    train = [row for row in examples if row["partition"] == "train"]
    sentences = [re.sub(r"[\W_]+", "", row["utt"].lower()) for row in train]
    labels = [row["intent"] == "weather_query" for row in train]
    vectorizer = TfidfVectorizer(analyzer="char", ngram_range=(1, 3), max_features=3600)
    matrix = vectorizer.fit_transform(sentences)
    model = LogisticRegression(C=8, class_weight="balanced", max_iter=500)
    model.fit(matrix, labels)

    weights = {
        char: [round(float(vectorizer.idf_[index]), 6), round(float(model.coef_[0, index]), 6)]
        for char, index in sorted(vectorizer.vocabulary_.items())
    }
    args.output.write_text(
        json.dumps({"bias": round(float(model.intercept_[0]), 6), "weights": weights}, ensure_ascii=False, indent=1)
        + "\n",
        encoding="utf-8",
    )
    print(f"{len(train)} training rows, {sum(labels)} weather queries, {len(weights)} features")


if __name__ == "__main__":
    main()
