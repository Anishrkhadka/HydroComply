"""src/compliance_check.py  
Contains functions used for water quality compliance checks."""

import numpy as np
import pandas as pd
from tqdm import tqdm

# Rules - normalised to lowercase determinand names
def default_compliance_rules():
    return {
        "dissolved oxygen": lambda x: x > 4,
        "ph":               lambda x: (x > 6.5) & (x < 8.5),
        "ammonium":         lambda x: x < 0.5,
        "turbidity":        lambda x: x < 25,
        "temperature":      lambda x: x < 20,
    }

#  Helpers 
def _status_from_flag(flag):
    out = pd.Series("not-evaluated", index=flag.index, dtype=object)
    out[flag == True]  = "compliant"
    out[flag == False] = "non-compliant"
    out[flag.astype(object) == "needs-review"] = "needs-review"
    out[flag.isna()] = "not-evaluated"
    return out


def _clean_prop(s):
    """Normalise determinand names: lowercase, trim, replace hyphens & underscores with spaces."""
    return (
        s.astype(str)
         .str.lower()
         .str.strip()
         .str.replace("[-_]", " ", regex=True)   # handles 'dissolved-oxygen'
         .str.replace(r"\s+", " ", regex=True)   # collapse multiple spaces
    )


def check_compliance(
    dq_df,
    *,
    evaluate_when=("valid",),         # DQ states considered evaluable
    anomaly_policy="review",          # {'review','fail','ignore'}
    missing_policy="not_evaluated",   # {'not_evaluated','fail'}
    sparse_policy="review",           # {'review','not_evaluated','fail','treat_as_valid'}
    property_col="observed_property",
    value_col="value",
    dq_col="dq_status",
):
    """
    Run per-determinand compliance checks based on data quality and policy settings.

    evaluate_when : DQ states eligible for compliance evaluation (default: only 'valid').
    anomaly_policy : {'review','fail','ignore'} - How to handle dq_status == 'anomaly'.
    missing_policy : {'not_evaluated','fail'} - How to handle dq_status == 'missing'.
    sparse_policy : {'review','not_evaluated','fail','treat_as_valid'}
        How to handle dq_status == 'sparse'.
        - 'treat_as_valid' evaluates sparse rows as if they were valid.

    """

    # Load rules and prepare data
    rules = default_compliance_rules()
    df = dq_df.copy()
    df["property_clean"] = _clean_prop(df[property_col])

    dq_state = df[dq_col].astype(str).str.lower()
    is_missing = dq_state.eq("missing")
    is_anomaly = dq_state.eq("anomaly")
    is_sparse  = dq_state.eq("sparse")

    # Start as NaN = not evaluated
    compliance_flag = pd.Series(np.nan, index=df.index, dtype=object)

    # Apply DQ policies before running rules
    if missing_policy == "fail":
        compliance_flag[is_missing] = False

    if anomaly_policy == "fail":
        compliance_flag[is_anomaly] = False
    elif anomaly_policy == "review":
        compliance_flag[is_anomaly] = "needs-review"

    if sparse_policy == "fail":
        compliance_flag[is_sparse] = False
    elif sparse_policy == "review":
        compliance_flag[is_sparse] = "needs-review"
    # 'not_evaluated' leaves NaN; 'treat_as_valid' handled below

    # Identify rows eligible for rule evaluation
    can_evaluate = (
        dq_state.isin(set(evaluate_when))
        | (is_anomaly & (anomaly_policy == "ignore"))
        | (is_sparse  & (sparse_policy  == "treat_as_valid"))
    )

    # Apply each rule to its determinand
    for name, rule in tqdm(rules.items(), desc="Checking compliance rules", unit="rule"):
        idx = df.index[
            (df["property_clean"].eq(name)) & can_evaluate & compliance_flag.isna()
        ]
        if len(idx) == 0:
            continue
        try:
            result = rule(df.loc[idx, value_col])
            compliance_flag.loc[idx] = pd.Series(result, index=idx).astype(bool)
        except Exception:
            # Any unexpected issue goes to review
            compliance_flag.loc[idx] = "needs-review"

    # Assign results
    df["compliance_flag"] = compliance_flag.astype("object")
    df["compliance_status"] = _status_from_flag(df["compliance_flag"])

    return df
