package com.nifty.sellerfootprint.data

import com.nifty.sellerfootprint.model.DailyVolatilityRecord
import java.time.LocalDate
import java.util.Locale
import kotlin.math.sqrt

/**
 * Corrected FOVOLT parser.
 *
 * The existing NseReportParsers.parseFoVolatilityCsv looks up exact header text such as
 * "CURRENT DAY UNDERLYING DAILY VOLATILITY (E)". NSE's current header is
 * "Current Day Underlying Daily Volatility (E) = Sqrt (0.995*D*D + 0.005* C*C)", and the
 * annualised column is "Underlying Annualised Volatility (F) = E*sqrt(365)". Both exact
 * lookups miss, so the existing parser returns null for every real file.
 *
 * This version matches the stable part of each header name instead. The existing project
 * is not modified; this file is kept in the new kit.
 */
object NseFovoltParserFix {

    fun parse(csvText: String, tradeDate: LocalDate): DailyVolatilityRecord? {
        if (csvText.isBlank() || csvText.trimStart().startsWith("<")) return null
        val lines = csvText.trimStart('\uFEFF').lineSequence().filter { it.isNotBlank() }.toList()
        if (lines.size < 2) return null

        val headers = NseReportParsers.splitCsvLine(lines[0])
            .map { it.trim().removeSurrounding("\"").uppercase(Locale.ENGLISH) }
        fun column(prefix: String): Int = headers.indexOfFirst { it.startsWith(prefix) }

        val symbolIdx = column("SYMBOL")
        val closeIdx = column("UNDERLYING CLOSE PRICE (A)")
        val dailyIdx = column("CURRENT DAY UNDERLYING DAILY VOLATILITY (E)")
        val annualIdx = column("UNDERLYING ANNUALISED VOLATILITY (F)")
        if (symbolIdx < 0 || dailyIdx < 0) return null

        for (line in lines.drop(1)) {
            val cols = NseReportParsers.splitCsvLine(line).map { it.trim() }
            if (cols.getOrNull(symbolIdx) != "NIFTY") continue
            val daily = cols.getOrNull(dailyIdx)?.toDoubleOrNull() ?: continue
            if (daily <= 0.0) continue
            val annual = cols.getOrNull(annualIdx)?.toDoubleOrNull() ?: (daily * sqrt(365.0))
            val close = cols.getOrNull(closeIdx)?.toDoubleOrNull() ?: 0.0
            return DailyVolatilityRecord(
                tradeDate = tradeDate,
                underlyingClose = close,
                dailyVolatility = daily,
                annualizedVolatility = annual
            )
        }
        return null
    }
}
