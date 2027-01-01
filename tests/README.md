# Tests

You need Python 3.9 or later. Nothing has to be installed. Run these from the top folder of this repository.

| To | Run | Takes about |
| --- | --- | --- |
| Run all the tests | `python3 -B -m unittest discover -s tests` | Half a minute |
| Run one group | `python3 -B tests/test_helper.py UncertainWrites` | A few seconds |
| Check that the tests protect each safeguard | `python3 -B tests/break_safeguards.py` | Several minutes |

A good run ends with `OK`. The last command ends by saying how many safeguards were caught, and exits with an error if one was missed.

## What is here

| File | Purpose |
| --- | --- |
| `test_helper.py` | What the helper does |
| `test_documents.py` | That the instructions, the helper and the contract agree, and that nothing private is in the package |
| `break_safeguards.py` | Breaks one safeguard at a time in a copy, and checks that a test fails |
| `stand_in_oiii.py` | An imitation of OIII that runs in memory, on this computer only |
| `openapi-0.7.0.json` | OIII's public contract, as published on 1 January 2027 |
| `permission.txt` | The Assembly inclusion permission, as published on the same day |
| `make_contract.py` | Makes the skill's `scripts/contract.json` from a contract |

The groups in `test_helper.py` are `RegistrationPreview`, `CompletePermission`, `ContractDrift`, `UncertainWrites`, `KeptFromBefore` and `NothingSecretWasPrinted`. The last one checks everything the others printed, so it has to run together with them.

## What they cannot show

`stand_in_oiii.py` was written from OIII's public contract, guide and terms. It is not OIII's code, so passing does not prove that the live service behaves the same way. Three of its details are assumptions about the live service:

- Contributions are recognised by identity, for 24 hours.
- Reports are recognised by network.
- A recovery credential can be registered only once.

The helper does not rely on these being generous. If OIII forgets sooner than 12 hours, it still looks for what it sent before repeating it.

## When OIII's contract changes

1. Read what changed, and update the helper, its instructions and the stand-in to match.
2. Save the new contract here as `openapi-VERSION.json`, and change that name in the tests.
3. Run `python3 tests/make_contract.py tests/openapi-VERSION.json > skills/oiii-participate/scripts/contract.json`.
4. Run all the tests.

Do not do step 3 on its own. It would tell the helper to accept changes that nobody has read.
