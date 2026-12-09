"""The database's errors, which end the work at hand, as a deadlock Frappe retries a job for,
rather than being reported as its outcome."""

import frappe


def of_the_database(error: BaseException) -> bool:
    """Whether the error is the database's: Frappe's for a deadlock or a timeout, else one of the
    driver Frappe uses, PyMySQL or mysqlclient: its DatabaseError, which its OperationalError
    extends, or its InterfaceError."""
    db = frappe.db
    driver = db.OperationalError.__base__, getattr(db, "InterfaceError", db.OperationalError)
    return isinstance(error, (frappe.QueryDeadlockError, frappe.QueryTimeoutError, *driver))


def ends_the_transaction(error: BaseException) -> bool:
    """Whether the database ended the transaction or the connection: a deadlock, a wait for a
    lock, or a connection lost; not an error of a query alone, as a column that doesn't exist,
    after which the transaction goes on."""
    db = frappe.db
    return (
        isinstance(error, (frappe.QueryDeadlockError, frappe.QueryTimeoutError))
        or db.is_deadlocked(error)
        or db.is_timedout(error)
        or db.is_interface_error(error)
    )
