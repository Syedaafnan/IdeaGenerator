from __future__ import annotations

import random

from app.engine import evaluate
from helpers import D, cfg, make_request, objection


def test_same_input_gives_same_output():
    req = make_request(objections=[objection(D.DEMAND)], confidences={D.RISK: 0.5})
    a = evaluate(req, cfg()).model_dump()
    b = evaluate(req, cfg()).model_dump()
    c = evaluate(req.model_copy(deep=True), cfg()).model_dump()
    assert a == b == c


def test_order_of_the_score_list_does_not_matter():
    req = make_request(confidences={D.RISK: 0.5})
    shuffled = req.model_copy(deep=True)
    random.Random(7).shuffle(shuffled.scores)
    assert evaluate(req, cfg()).model_dump() == evaluate(shuffled, cfg()).model_dump()


def test_request_is_not_modified():
    req = make_request(objections=[objection(D.DEMAND)])
    before = req.model_dump()
    evaluate(req, cfg())
    assert req.model_dump() == before
