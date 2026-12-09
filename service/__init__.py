"""ShelfGuard web application service.

A FastAPI service around the use case. It runs the same blocks as `make eval` (through
usecase.run.run_usecase) and keeps what a client needs between runs in an application
database: users, settings, runs, findings, analyst cases, the dispute ledger and an audit
trail. The blocks and contract/ know nothing about it.
"""
