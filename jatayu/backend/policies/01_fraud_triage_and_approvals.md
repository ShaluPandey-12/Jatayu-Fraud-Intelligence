# Fraud Triage and Approval Policy (SAMPLE)

> SAMPLE POLICY written for the Jatayu demo. Replace with your bank's own documents (upload PDF/MD in the Policies page).

## Severity levels and response times
Critical alerts (risk score 75 or above) must be reviewed within 15 minutes. High alerts (55 to 74) within 2 hours. Medium alerts (40 to 54) by the end of the same business day. Alerts closer to the threshold are the best candidates for labelling because they teach the model the most.

## Manager approval is mandatory
The AI agent only recommends. No account freeze, transfer hold or beneficiary block may be applied without an explicit approval by the branch manager. Every approval, dismissal and escalation must carry a short reason and is written to the audit log.

## Escalation criteria
Escalate to senior fraud operations when three or more customer accounts are linked to the same suspicious beneficiary, when one device or IP address is shared by unrelated customers, when the total exposure of a case exceeds ten lakh rupees, or when the evidence is mixed and the manager cannot decide.

## Closing a case as a false positive
Dismiss only after the customer or the account history explains the activity. Write the explanation in the notes so the system can recall it for similar future cases. Repeated false positives for the same pattern mean the alert threshold or signal weights need tuning.
