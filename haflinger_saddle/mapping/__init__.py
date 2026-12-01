"""The mapping between ERPNext's documents and Haflinger's model, in plain Python.

It takes and returns plain data, such as a document's `as_dict()`, and imports nothing of Frappe
or ERPNext, so that it is tested without a bench (ADR-002).
"""
