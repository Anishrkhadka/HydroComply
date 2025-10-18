import numpy as np
import pandas as pd
from typing import Dict, Callable, Iterable, Literal, Tuple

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


# Main 
# def check_compliance(
#     dq_df,
#     *,
#     evaluate_when= ("valid",),  # DQ states considered evaluable
#     anomaly_policy= "review",
#     missing_policy= "not_evaluated",
#     sparse_policy= "review",
#     property_col = "observed_property",
#     value_col= "value",
#     dq_col= "dq_status"):
#     """
#     Per-determinand + overall compliance checks.

#     Parameters
#     ----------
#     dq_df : DataFrame
#         Output of tag_data_quality(...). Must include datetime_utc, station_notation,
#         observed_property, value, dq_status. (Unit is optional but useful.)
#     evaluate_when : iterable of DQ states
#         DQ states that are eligible for compliance evaluation (default: only 'valid').
#     anomaly_policy : {'review','fail','ignore'}
#         How to treat rows with dq_status == 'anomaly'.
#     missing_policy : {'not_evaluated','fail'}
#         How to treat rows with dq_status == 'missing'.
#     sparse_policy : {'review','not_evaluated','fail','treat_as_valid'}
#         How to treat rows with dq_status == 'sparse'.
#         - 'treat_as_valid' evaluates against rules despite being sparse.
#     Returns
#     -------
#     (df_with_compliance, overall_df)
#       df_with_compliance : original rows + compliance_flag + compliance_status
#       overall_df : per (station_notation, datetime_utc) overall flag & status
#     """
   
#     rules = default_compliance_rules()
#     df = dq_df.copy()

#     df["property_clean"] = _clean_prop(df[property_col])
#     # Start with NaN (not-evaluated)
#     flag = pd.Series(np.nan, index=df.index, dtype=object)

#     # Policy handling for non-evaluable DQ states
#     dq = df[dq_col].astype(str).str.lower()

#     # missing
#     if missing_policy == "fail":
#         flag[dq == "missing"] = False
#     # else leave as NaN (not-evaluated)

#     # anomaly
#     if anomaly_policy == "fail":
#         flag[dq == "anomaly"] = False
#     elif anomaly_policy == "review":
#         flag[dq == "anomaly"] = "needs-review"
#     # 'ignore' --> we will evaluate via rules below

#     # sparse
#     if sparse_policy == "fail":
#         flag[dq == "sparse"] = False
#     elif sparse_policy == "review":
#         flag[dq == "sparse"] = "needs-review"
#     elif sparse_policy == "not_evaluated":
#         # leave as NaN
#         pass
    
#     # Evaluate rules where permitted
#     evaluable_states = set(evaluate_when)
#     can_eval = dq.isin(evaluable_states) | (dq.eq("anomaly") & (anomaly_policy == "ignore")) | (dq.eq("sparse") & (sparse_policy == "treat_as_valid"))

#     for name, rule in rules.items():
#         mask_prop = df["property_clean"].eq(name)
#         idx = df.index[mask_prop & can_eval]
#         if len(idx):
#             try:
#                 res = rule(df.loc[idx, value_col])
#                 # Ensure boolean result aligned to idx
#                 flag.loc[idx] = pd.Series(res.values, index=idx).astype(bool)
#             except Exception:
#                 # If rule blows up (e.g., wrong unit), mark for review
#                 flag.loc[idx] = "needs-review"

#     df["compliance_flag"] = flag
#     df["compliance_status"] = _status_from_flag(df["compliance_flag"])


#     return df

def check_compliance(
    dq_df,
    *,
    evaluate_when= ("valid",),
    anomaly_policy= "review",
    missing_policy= "not_evaluated",
    sparse_policy= "review",
    property_col = "observed_property",
    value_col= "value",
    dq_col= "dq_status" ):
    """
    Per-determinand + overall compliance checks.

    Parameters
    ----------
    dq_df : DataFrame
        Output of tag_data_quality(...). Must include datetime_utc, station_notation,
        observed_property, value, dq_status. (Unit is optional but useful.)
    evaluate_when : iterable of DQ states
        DQ states that are eligible for compliance evaluation (default: only 'valid').
    anomaly_policy : {'review','fail','ignore'}
        How to treat rows with dq_status == 'anomaly'.
    missing_policy : {'not_evaluated','fail'}
        How to treat rows with dq_status == 'missing'.
    sparse_policy : {'review','not_evaluated','fail','treat_as_valid'}
        How to treat rows with dq_status == 'sparse'.
        - 'treat_as_valid' evaluates against rules despite being sparse.
    Returns
    -------
    (df_with_compliance, overall_df)
      df_with_compliance : original rows + compliance_flag + compliance_status
      overall_df : per (station_notation, datetime_utc) overall flag & status
    """

    rules = default_compliance_rules()
    df = dq_df.copy()
    df["property_clean"] = _clean_prop(df[property_col])

    dq = df[dq_col].astype(str).str.lower()
    is_missing = dq.eq("missing")
    is_anom    = dq.eq("anomaly")
    is_sparse  = dq.eq("sparse")

    flag = pd.Series(np.nan, index=df.index, dtype=object)

    if missing_policy == "fail":
        flag[is_missing] = False

    if anomaly_policy == "fail":
        flag[is_anom] = False
    elif anomaly_policy == "review":
        flag[is_anom] = "needs-review"

    if sparse_policy == "fail":
        flag[is_sparse] = False
    elif sparse_policy == "review":
        flag[is_sparse] = "needs-review"
    # 'not_evaluated' leaves NaN; 'treat_as_valid' handled below

    can_eval = (
        dq.isin(set(evaluate_when))
        | (is_anom   & (anomaly_policy == "ignore"))
        | (is_sparse & (sparse_policy  == "treat_as_valid"))
    )

    for name, rule in rules.items():
        idx = df.index[df["property_clean"].eq(name) & can_eval & flag.isna()]
        if len(idx):
            try:
                res = rule(df.loc[idx, value_col])
                flag.loc[idx] = pd.Series(res.values, index=idx).astype(bool)
            except Exception:
                flag.loc[idx] = "needs-review"

    df["compliance_flag"] = flag.astype("object")
    df["compliance_status"] = _status_from_flag(df["compliance_flag"])
    return df
