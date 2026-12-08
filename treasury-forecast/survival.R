# Fit an as-of Kaplan-Meier payment-age curve. Censored invoices enter the risk set.
args <- commandArgs(trailingOnly=TRUE)
book <- read.csv(args[1])
day <- 0:(max(book$duration) + 91)
events <- tabulate(1L + book$duration[book$settled == 1], length(day))
at_risk <- rev(cumsum(rev(tabulate(1L + book$duration, length(day)))))
survival <- cumprod(1 - events / pmax(1, at_risk))
write.csv(data.frame(day, cdf=1-survival), args[2], row.names=FALSE)
