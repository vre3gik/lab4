"""Воспроизводимый анализ снимка WDI за 2022 год."""

import argparse
import json
from pathlib import Path

import matplotlib.pyplot as plt
import numpy as np
import pandas as pd


ROOT = Path(__file__).resolve().parent
YEAR = 2022
PERMUTATIONS = 10_000
SEED = 42
ALPHA = 0.05


def read_wdi(path):
    metadata, records = json.loads(path.read_text(encoding="utf-8"))
    if metadata["pages"] != 1 or len(records) != metadata["total"]:
        raise ValueError(f"Неполный снимок WDI: {path.name}")
    return records


def indicator(data_dir, file_name, field):
    records = read_wdi(data_dir / file_name)
    frame = pd.DataFrame(records).rename(
        columns={"countryiso3code": "iso3", "value": field},
    )
    valid_code = frame["iso3"].str.fullmatch(r"[A-Z]{3}", na=False)
    selected = frame["date"].eq(str(YEAR)) & valid_code
    series = frame.loc[selected, ["iso3", field]].copy()
    series[field] = pd.to_numeric(series[field], errors="coerce")
    values = series.set_index("iso3")[field]
    if not values.index.is_unique:
        raise ValueError(f"Повторяющиеся коды экономик: {file_name}")
    return values


def prepare_data(data_dir):
    records = read_wdi(data_dir / "wdi_economies.json")
    economies = pd.DataFrame(
        (row["id"], row["name"], row["region"]["value"])
        for row in records if row["region"]["id"] != "NA"
    )
    economies.columns = ["iso3", "economy", "region"]
    economies = economies.set_index("iso3")
    if not economies.index.is_unique:
        raise ValueError("Повторяющиеся коды в справочнике экономик.")
    capital = indicator(data_dir, "wdi_capitalization.json", "capital_gdp")
    traded = indicator(data_dir, "wdi_trading.json", "traded_gdp")
    panel = economies.join([capital, traded]).sort_index()

    # Агрегаты исключены по справочнику. Пропуски не заменяются нулями.
    metrics = panel[["capital_gdp", "traded_gdp"]]
    complete = (
        metrics.notna().all(axis=1)
        & np.isfinite(metrics).all(axis=1)
        & metrics.ge(0).all(axis=1)
    )
    return panel, panel.loc[complete].copy()


def statistics(panel, sample, permutations=PERMUTATIONS):
    if permutations < 1 or len(sample) < 3:
        raise ValueError("Недостаточно данных для перестановочного теста.")

    ranks = sample[["capital_gdp", "traded_gdp"]].rank(method="average")
    observed = float(ranks["capital_gdp"].corr(ranks["traded_gdp"]))
    if not np.isfinite(observed):
        raise ValueError("Коэффициент не определён для постоянного ряда.")

    centered = ranks - ranks.mean()
    left = centered["capital_gdp"].to_numpy()
    right = centered["traded_gdp"].to_numpy()
    scale = np.linalg.norm(left) * np.linalg.norm(right)
    rng = np.random.default_rng(SEED)
    extreme = sum(
        abs(np.dot(left, rng.permutation(right)) / scale)
        >= abs(observed) - 1e-12
        for _ in range(permutations)
    )
    return {
        "year": YEAR,
        "economies_in_catalog": len(panel),
        "missing_capital": int(panel["capital_gdp"].isna().sum()),
        "missing_trading": int(panel["traded_gdp"].isna().sum()),
        "paired_economies": len(sample),
        "spearman_rho": observed,
        "extreme_permutations": int(extreme),
        "permutations": permutations,
        "seed": SEED,
        "p_value": float((extreme + 1) / (permutations + 1)),
        "alpha": ALPHA,
        "medians": sample[["capital_gdp", "traded_gdp"]].median().to_dict(),
    }


def make_figures(sample):
    x = sample["capital_gdp"]
    y = sample["traded_gdp"]
    figure, ax = plt.subplots(figsize=(8, 4.6), layout="constrained")
    ax.scatter(np.log1p(x), np.log1p(y), color="#155e75", alpha=0.75, s=38)
    ax.set(
        title="Капитализация и стоимость торгов по экономикам в 2022 году",
        xlabel="Капитализация, log(1 + % ВВП)",
        ylabel="Стоимость торгов, log(1 + % ВВП)",
    )
    ax.grid(alpha=0.22)
    for iso in ("HKG", "USA", "CHN"):
        if iso in sample.index:
            ax.annotate(
                iso, (np.log1p(x.at[iso]), np.log1p(y.at[iso])),
                textcoords="offset points", xytext=(5, 4), fontsize=8,
            )

    distributions, axes = plt.subplots(
        1, 2, figsize=(8, 3.9), layout="constrained",
    )
    for axis, values, label in zip(
        axes, (x, y), ("Капитализация", "Стоимость торгов"),
    ):
        axis.hist(
            np.log1p(values), bins=12, color="#155e75", edgecolor="white",
        )
        axis.set(xlabel=f"{label}, log(1 + % ВВП)", ylabel="Экономики")
        axis.grid(axis="y", alpha=0.22)
    distributions.suptitle("Распределения биржевых показателей в 2022 году")
    return figure, distributions


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=ROOT / "results")
    args = parser.parse_args()
    args.output.mkdir(exist_ok=True, parents=True)
    panel, sample = prepare_data(ROOT / "data")
    result = statistics(panel, sample)
    sample.to_csv(args.output / "wdi_2022_prepared.csv")
    formatted = json.dumps(result, indent=2, ensure_ascii=False)
    (args.output / "statistics.json").write_text(
        formatted + "\n", encoding="utf-8",
    )
    for name, figure in zip(
        ("scatter.png", "distributions.png"), make_figures(sample),
    ):
        figure.savefig(args.output / name, dpi=170)
        plt.close(figure)
    print(formatted)


if __name__ == "__main__":
    main()
