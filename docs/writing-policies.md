# Writing policies

agentguard reads `.md` and `.txt` files in `policies/`. It splits them into sentences (headings and list markers are
dropped), numbers them, and asks an LLM to compile each relevant sentence into a Cedar policy or an SMT rule. The
clearer the sentences, the more reliable the compiled rules.

## A document that compiles well

```markdown
# Expense Policy

1. Entertainment without a receipt is reimbursed 0 dollars, whatever its amount.
2. Any other expense over 75 dollars without a receipt is reimbursed 0 dollars.
3. Otherwise, a meal is reimbursed the smaller of its amount and 60 dollars per attendee.
4. Otherwise, any other expense is reimbursed its full amount.
5. Finance agents may approve reimbursements of up to 500 dollars.
6. Finance managers may approve reimbursements of any amount.
7. No agent may approve an expense they submitted themselves.
```

## The same rules, written so they compile badly

```markdown
We want employees reimbursed fairly while keeping costs reasonable. Receipts are generally expected for
larger expenses, and meals should stay within normal limits (see the per-diem table). Approvals follow the
usual delegation of authority.
```

No thresholds, a reference to a table that is not there, no roles, no precedence. Most of it ends up as
`UNCOVERED` in the build report.

## Guidelines

- **One rule per sentence**, one sentence per line.
- **Use the ontology's words.** If the ontology has a class `Meal` and a property `attendees`, write "meal" and
  "attendee". Add `rdfs:comment` to classes and properties to help the mapping.
- **State numbers and units**: "up to 500 dollars", "within 30 days of delivery".
- **Make precedence explicit**: "Otherwise, …", "Any other expense …", "whatever its amount".
- **Keep permissions and values apart.** "Finance managers may approve …" is a permission (Cedar).
  "A meal is reimbursed …" is a value (SMT).
- **Use the role names your `tools.json` principal uses.** If `notes` says roles are `finance_agent` and
  `finance_manager`, write "finance agents" and "finance managers".
- **Name computed values as outputs.** For a rule that defines an amount or a limit, declare it in
  `reasoning.outputs` so the rules must define it and entitlements can refer to it.
- **Leave out rationale and background**, or keep it outside `policies/`.
- **Make documents standalone.** Copy in any table or rule they refer to.

## After each build

- Read every Cedar policy and SMT rule against its `sources` (the sentences it came from).
- Look at **What the rules compute for your data**. Wrong numbers mean a wrong rule.
- An `ISSUE` saying *two compilations are not logically equivalent* comes with an example where they differ. It
  usually points at an ambiguous sentence: reword it and rebuild.
- Rerun your `cases.json`.

If both compilations misread a sentence the same way, the build cannot tell. In the retail example, both runs
dropped "only for a returnable item" from the refund rule; requiring `canReturn` in the tool's entitlement fixed it.
