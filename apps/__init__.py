"""The three independent x402 parties, each runnable on its own:

* ``apps.seller``      — a seller service (hosts resources, verifies signatures,
                          fulfils). Does NOT touch the chain.
* ``apps.facilitator`` — us: a service directory + x402 relay + on-chain
                          settlement (submits the authorization, pays the gas).
* ``apps.buyer``       — a buyer client (own wallet; discovers, signs, pays).

All three build on the shared ``x402`` library and talk to each other over HTTP.
This is the "three-party topology" (Option A): the facilitator settles and pays
gas; the seller verifies and fulfils; the buyer signs.
"""
