import os

CSV_PATH = "/data/count_records.csv"
OUTPUT_PATH = "/data/count_summary.txt"


def summarize():
    totals = [0, 0, 0, 0]
    records = 0
    skipped = 0
    with open(CSV_PATH, "r") as source:
        for line in source:
            line = line.strip()
            if not line or line.startswith("time,"):
                continue
            parts = line.split(",")
            try:
                if len(parts) != 7:
                    raise ValueError("invalid column count")
                values = [int(parts[i]) for i in range(1, 6)]
                if min(values) < 0 or sum(values[:4]) != values[4]:
                    raise ValueError("invalid counts")
            except ValueError:
                skipped += 1
                continue
            for i in range(4):
                totals[i] += values[i]
            records += 1

    report = (
        "COUNT SUMMARY\n"
        "Source: %s\n"
        "Valid records: %d\n"
        "Skipped rows: %d\n"
        "RED: %d\nYELLOW: %d\nBLUE: %d\nGREEN: %d\n"
        "TOTAL: %d\n"
        "Counts sum saved snapshots; the same object may appear in multiple records.\n"
    ) % (CSV_PATH, records, skipped, totals[0], totals[1], totals[2], totals[3], sum(totals))

    with open(OUTPUT_PATH, "w") as target:
        target.write(report)
    if hasattr(os, "sync"):
        os.sync()
    print(report)
    print("SUMMARY SAVED:", OUTPUT_PATH)


try:
    summarize()
except Exception as error:
    print("SUMMARY ERROR:", error)
