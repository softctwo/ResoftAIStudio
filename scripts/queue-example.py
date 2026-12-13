"""The CSVs in the public practice ZIP are the exact inputs of the browser exercise."""

from argparse import ArgumentParser
from pathlib import Path
from zipfile import ZipFile, ZipInfo, ZIP_DEFLATED
import json


def example(left):
    rows = ["借据号,余额,机构,风险等级,业务种类"]
    for i in range(1, 961):
        base = 20000 + i * 100
        value = base
        grade = "01"
        if 781 <= i <= 820:
            grade = "03"
        if 821 <= i <= 840:
            grade = "02"
        kind = "11"
        if left:
            if i <= 600:
                value += 20 if i % 3 else -10
            elif i <= 720:
                grade = "02"
            elif i <= 780:
                grade = "1"
            elif i <= 820:
                grade = "02"
            elif i <= 840:
                grade = ""
            elif i <= 920:
                value *= 100
            else:
                value += 500
                kind = "02"
        rows.append(f"JK{i:06},{value},0{10 + i % 4},{grade},{kind}")
    return ("\n".join(rows) + "\n").encode("utf-8-sig")


def main():
    args = ArgumentParser()
    args.add_argument("--create", type=Path)
    args.add_argument("--verify", type=Path)
    opt = args.parse_args()
    files = {"current.csv": example(True), "previous.csv": example(False)}
    if opt.create:
        with ZipFile(opt.create, "x") as archive:
            for name, data in files.items():
                archive.writestr(ZipInfo(name), data, compress_type=ZIP_DEFLATED)
    if opt.verify:
        with ZipFile(opt.verify) as archive:
            assert archive.namelist() == list(files)
            for name, data in files.items():
                assert archive.read(name) == data
    if not opt.create and not opt.verify:
        print(json.dumps([v.decode() for v in files.values()]))


if __name__ == "__main__":
    main()
