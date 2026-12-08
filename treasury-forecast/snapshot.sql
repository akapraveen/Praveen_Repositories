-- End-of-Sunday information set. A later settlement is visible only as an open invoice.
SELECT customerID AS customer, InvoiceAmount AS amount,
       CAST(julianday(:origin)-julianday(InvoiceDate) AS INTEGER) AS age,
       CAST(julianday(DueDate)-julianday(:origin) AS INTEGER) AS until_due,
       CAST(julianday(MIN(SettledDate,:origin))-julianday(InvoiceDate) AS INTEGER) AS duration,
       (SettledDate <= :origin) AS settled
FROM invoices
WHERE InvoiceDate <= :origin
ORDER BY invoiceNumber
