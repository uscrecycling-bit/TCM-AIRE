import math

import pytest

from tcm_aire.math import bayes, dynamics, fuzzy, graph, stats


def test_triangular():
    assert fuzzy.triangular(5, 0, 5, 10) == 1.0
    assert fuzzy.triangular(2.5, 0, 5, 10) == 0.5
    assert fuzzy.triangular(-1, 0, 5, 10) == 0.0


def test_syndrome_score_primary_cap():
    w = {"a": 1.0, "b": 1.0}
    assert fuzzy.syndrome_score({"a": 1, "b": 1}, w) == 1.0
    assert fuzzy.syndrome_score({"b": 1}, w, frozenset({"a"})) == 0.5


def test_naive_bayes_posterior():
    post = bayes.naive_bayes_posterior({"A": 0.5, "B": 0.5}, {"A": {"x": 0.9}, "B": {"x": 0.1}}, {"x"})
    assert post["A"] == pytest.approx(0.9)
    assert sum(post.values()) == pytest.approx(1.0)


def test_entropy():
    assert bayes.entropy({"a": 0.5, "b": 0.5}) == pytest.approx(1.0)


def test_markov_stationary():
    P = {"a": {"a": 0.9, "b": 0.1}, "b": {"a": 0.5, "b": 0.5}}
    pi = dynamics.stationary(P)
    assert pi["a"] == pytest.approx(5 / 6)


def test_markov_invalid():
    with pytest.raises(ValueError):
        dynamics.evolve({"a": 1}, {"a": {"a": 0.5}}, 1)


def test_association_rules():
    tx = [{"麻黄", "桂枝", "甘草"}, {"麻黄", "桂枝"}, {"桂枝", "芍药", "甘草"}, {"桂枝", "甘草"}]
    rules = graph.association_rules(tx, 0.4, 0.6)
    pair = {(r["antecedent"], r["consequent"]) for r in rules}
    assert ("麻黄", "桂枝") in pair


def test_wilson_ci():
    lo, hi = stats.wilson_ci(50, 100)
    assert lo == pytest.approx(0.4038, abs=1e-3) and hi == pytest.approx(0.5962, abs=1e-3)


def test_bh():
    q = stats.benjamini_hochberg([0.01, 0.04, 0.03, 0.2])
    assert q[0] == pytest.approx(0.04) and q[3] == pytest.approx(0.2)


def test_permutation_reproducible():
    a, b = [1, 2, 3, 4, 5], [6, 7, 8, 9, 10]
    p1 = stats.permutation_test(a, b, 2000, seed=1)
    assert p1 == stats.permutation_test(a, b, 2000, seed=1)
    assert p1 < 0.05


def test_cohens_d_and_calibration():
    assert stats.cohens_d([1, 2, 3], [1, 2, 3]) == 0
    assert stats.brier_score([1.0, 0.0], [1, 0]) == 0
    assert stats.expected_calibration_error([0.9] * 10, [1] * 9 + [0]) == pytest.approx(0.0)
    assert not math.isnan(stats.cohens_d([1, 2, 4], [2, 3, 5]))
