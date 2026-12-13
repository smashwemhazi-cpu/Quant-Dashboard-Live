"""Research pipeline: labels, leak-free validation, overfitting statistics, ML trade filter.

    labels.py    triple-barrier labelling of bar-based signals, costs included
    signals.py   primary signals to research (opening-range breakout)
    cv.py        purged k-fold with embargo, walk-forward splits
    stats.py     Sharpe, probabilistic and deflated Sharpe, PBO (CSCV), bootstrap CI
    features.py  leak-free entry features from RLOG2 trade logs and the VIX
    model.py     small L2 logistic regression (numpy), sklearn-compatible
    meta.py      walk-forward meta-labelling: does an ML filter beat "take every trade"?
    run.py       command line: python -m fund.research.run --log cbot_log.txt

Nothing here downloads data except run.py's optional --fetch-vix.
"""
