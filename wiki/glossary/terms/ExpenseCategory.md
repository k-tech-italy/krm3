---
description:  ""
template: term.html
terms:
  - glossary:
    - ExpenseCategory
---

# ExpenseCategory

_Django Model: core.ExpenseCategory_

A hierarchical classification of the reason for the <glossary:Expense>s

Examples:

  - Lodging (Alloggio)
  - Travel (Viaggio)
    - Fuel (Carburante)
    - Flights (Voli)
    - Parking (Parcheggio)

A category is shown with its ancestors' titles, separated by `:` (e.g. `Travel:Fuel`); the API
sends this as `fullTitle`.
