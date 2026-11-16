"""Training pipeline skeleton: prepare, train, evaluate, register.

Every step runs the trainer image (Dockerfile, trainer/task.py). The steps are placeholders: they hand
artifacts to each other so that the pipeline compiles and its plumbing can be tried out, and they contain no
model code. Replace the bodies in trainer/task.py, then add parameters and steps here as the model needs.
"""

from kfp import dsl

import settings

COMMAND = ["python", "-m", "trainer.task"]


@dsl.container_component
def prepare(dataset: dsl.Output[dsl.Dataset]):
    return dsl.ContainerSpec(
        image=settings.TRAINER_IMAGE,
        command=COMMAND,
        args=["prepare", "--dataset", dataset.path],
    )


@dsl.container_component
def train(dataset: dsl.Input[dsl.Dataset], model: dsl.Output[dsl.Model]):
    return dsl.ContainerSpec(
        image=settings.TRAINER_IMAGE,
        command=COMMAND,
        args=["train", "--dataset", dataset.path, "--model", model.path],
    )


@dsl.container_component
def evaluate(dataset: dsl.Input[dsl.Dataset], model: dsl.Input[dsl.Model], metrics: dsl.Output[dsl.Artifact]):
    return dsl.ContainerSpec(
        image=settings.TRAINER_IMAGE,
        command=COMMAND,
        args=["evaluate", "--dataset", dataset.path, "--model", model.path, "--metrics", metrics.path],
    )


@dsl.container_component
def register(model: dsl.Input[dsl.Model], metrics: dsl.Input[dsl.Artifact]):
    return dsl.ContainerSpec(
        image=settings.TRAINER_IMAGE,
        command=COMMAND,
        args=["register", "--model-uri", model.uri, "--metrics", metrics.path],
    )


@dsl.pipeline(name=settings.INSTANCE)
def pipeline():
    prepared = prepare()
    trained = train(dataset=prepared.outputs["dataset"])
    evaluated = evaluate(dataset=prepared.outputs["dataset"], model=trained.outputs["model"])
    register(model=trained.outputs["model"], metrics=evaluated.outputs["metrics"])
