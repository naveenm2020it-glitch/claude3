import com.nifty.sellerfootprint.data.NseFovoltParserFix
import com.nifty.sellerfootprint.data.NseReportParsers
import java.io.File
import java.time.LocalDate
import kotlin.system.exitProcess

fun main(args: Array<String>) {
    val text = File(args[0]).readText()
    val date = LocalDate.parse(args[1])
    var problems = 0
    fun check(name: String, ok: Boolean, detail: String) {
        if (!ok) problems++
        println("${if (ok) "PASS   " else "FAIL   "} $name: $detail")
    }

    // Original parser, for comparison
    val original = NseReportParsers.parseFoVolatilityCsv(text, date)
    check("original parser on real file returns null (confirms defect)", original == null, "returned ${original?.dailyVolatility}")

    val fixed = NseFovoltParserFix.parse(text, date)
    check("fixed parser finds NIFTY on real file", fixed != null, "dailyVol=${fixed?.dailyVolatility}")
    if (fixed == null) { println("PROBLEMS: ${problems}"); exitProcess(1) }

    // Independent check: read the NIFTY row by raw column position from the file
    val lines = text.lineSequence().filter { it.isNotBlank() }.toList()
    val headerCols = NseReportParsers.splitCsvLine(lines[0]).map { it.trim().uppercase() }
    val niftyCols = lines.drop(1).map { NseReportParsers.splitCsvLine(it).map { c -> c.trim() } }
        .first { it.getOrNull(headerCols.indexOf("SYMBOL")) == "NIFTY" }
    val rawDaily = niftyCols[headerCols.indexOfFirst { it.startsWith("CURRENT DAY UNDERLYING DAILY VOLATILITY") }].toDouble()
    val rawAnnual = niftyCols[headerCols.indexOfFirst { it.startsWith("UNDERLYING ANNUALISED VOLATILITY") }].toDouble()
    val rawClose = niftyCols[headerCols.indexOfFirst { it.startsWith("UNDERLYING CLOSE PRICE (A)") }].toDouble()

    check("daily volatility matches raw column", fixed.dailyVolatility == rawDaily, "fixed=${fixed.dailyVolatility} raw=$rawDaily")
    check("annualised volatility matches raw column", fixed.annualizedVolatility == rawAnnual, "fixed=${fixed.annualizedVolatility} raw=$rawAnnual")
    check("underlying close matches raw column", fixed.underlyingClose == rawClose, "fixed=${fixed.underlyingClose} raw=$rawClose")
    check("annualised is daily x sqrt(365) within rounding", Math.abs(fixed.annualizedVolatility - fixed.dailyVolatility * Math.sqrt(365.0)) < 0.0005,
        "ann=${fixed.annualizedVolatility} daily*sqrt365=${fixed.dailyVolatility * Math.sqrt(365.0)}")
    check("daily volatility in plausible range (0 to 0.2)", fixed.dailyVolatility in 0.0..0.2, "value=${fixed.dailyVolatility}")

    println("        NIFTY on ${date}: close=${fixed.underlyingClose} dailyVol=${fixed.dailyVolatility} annualVol=${fixed.annualizedVolatility}")
    println("PROBLEMS: $problems")
    exitProcess(if (problems == 0) 0 else 1)
}
