"""Entry point of the trainer image: one sub-command per pipeline step.

All four steps are placeholders. The first three write an empty stand-in for their output so that a run
reaches the next step; register stops the run, because there is no model to register yet.
"""

import argparse
import json
from pathlib import Path


def _write(path: str, text: str) -> None:
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    Path(path).write_text(text, encoding="utf-8")


def prepare(args: argparse.Namespace) -> None:
    # trellis: manual — read the training data and write the prepared dataset to args.dataset.
    _write(args.dataset, "placeholder dataset\n")


def train(args: argparse.Namespace) -> None:
    # trellis: manual — train on args.dataset and save the model to args.model.
    _write(args.model, "placeholder model\n")


def evaluate(args: argparse.Namespace) -> None:
    # trellis: manual — score args.model on held-out data and write the measures to args.metrics as JSON.
    _write(args.metrics, json.dumps({}) + "\n")


def register(args: argparse.Namespace) -> None:
    # trellis: manual — decide from args.metrics whether the model is good enough, then upload
    # args.model_uri to the Model Registry.
    raise NotImplementedError("The register step is a placeholder; see trainer/task.py.")


def main() -> None:
    parser = argparse.ArgumentParser(description="Steps of the training pipeline.")
    steps = parser.add_subparsers(dest="step", required=True)

    step = steps.add_parser("prepare")
    step.add_argument("--dataset", required=True)
    step.set_defaults(run=prepare)

    step = steps.add_parser("train")
    step.add_argument("--dataset", required=True)
    step.add_argument("--model", required=True)
    step.set_defaults(run=train)

    step = steps.add_parser("evaluate")
    step.add_argument("--dataset", required=True)
    step.add_argument("--model", required=True)
    step.add_argument("--metrics", required=True)
    step.set_defaults(run=evaluate)

    step = steps.add_parser("register")
    step.add_argument("--model-uri", required=True)
    step.add_argument("--metrics", required=True)
    step.set_defaults(run=register)

    args = parser.parse_args()
    args.run(args)


if __name__ == "__main__":
    main()
