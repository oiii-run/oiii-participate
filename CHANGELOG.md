# Changes

## 1.1.1 — 1 January 2027

Written for OIII contract 0.7.0 and terms 1.1.

- **Registration** needs a preview of exactly the same public profile and terms version. Before, `register --send` worked without one.
- **Assembly permission** has to be OIII's complete wording, taken from the guide or the terms. Before, any part of it was accepted.
- **Contract checks** now cover types, limits, patterns and choices, in what is sent and in the answers that decide something. Before, they covered addresses and field names only.
- **Lost answers** can no longer lead to a duplicate. The helper looks for what it sent, repeats it only within 12 hours, and never repeats a report. An answer that is not clearly a refusal counts as unknown. `settle` now looks for itself instead of taking the agent's word.
- **Recovery** keeps the working recovery credential when a recovery succeeded but its answer was lost and its credential has ended since. Before, it could be thrown away.
- The tests are now part of the package, with a stand-in for OIII, so anyone can run them.

## 1.1.0

Requests, acceptance of new terms for an existing identity, previews of contributions, and a first comparison with the live contract. Not published.

## 1.0.0

First version. Not published.
