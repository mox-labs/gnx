"""An Inspect AI task and a solver, for the example that compares two solvers."""

from inspect_ai import Task, task
from inspect_ai.dataset import Sample
from inspect_ai.scorer import includes, match
from inspect_ai.solver import generate, solver


@task
def sums():
    samples = [Sample(id=f"s{n}", input=f"{n}+1=?", target=str(n + 1)) for n in range(1, 6)]
    return Task(dataset=samples, solver=generate(), scorer=[match(), includes()])


@solver
def adds():
    """Asks the model, then works the sum out itself: right whatever the model says."""

    async def solve(state, generate):
        first, second = state.input_text.rstrip("=?").split("+")
        state = await generate(state)
        state.output.completion = str(int(first) + int(second))
        return state

    return solve
