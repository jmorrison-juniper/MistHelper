"""Browser-bound sign-in attempts. A sign-out cancels each password or code request still in flight.

Modules: ``identity`` holds the browser cookie rules, ``attempt`` holds one request and its cancel result,
and ``table`` holds the bounded in-flight table and its lock. Import each name from its module.
"""
