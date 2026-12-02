import com.nifty.sellerfootprint.data.NseReportParsers
import com.nifty.sellerfootprint.model.OptionSide
import java.io.ByteArrayInputStream
import java.io.File
import java.time.LocalDate
import kotlin.system.exitProcess

fun main(args: Array<String>) {
    val dir = File(args[0])
    val date = LocalDate.parse(args[1])
    val p = NseReportParsers
    var problems = 0
    fun report(name: String, ok: Boolean, detail: String) {
        if (!ok) problems++
        println("${if (ok) "OK      " else "PROBLEM "} $name: $detail")
    }

    // 1. F&O bhavcopy (real UDiFF zip)
    val zipBytes = File(dir, "bhavcopy.zip").readBytes()
    val csv = p.extractCsvFromZip(ByteArrayInputStream(zipBytes))
    report("bhavcopy extract", csv.isSuccess, csv.exceptionOrNull()?.message ?: "chars=${csv.getOrNull()?.length}")
    val recs = p.parseFoBhavcopyCsv(csv.getOrThrow(), date)
    report("bhavcopy parse", recs.isSuccess, recs.exceptionOrNull()?.message ?: "records=${recs.getOrNull()?.size}")
    val list = recs.getOrThrow()
    val ce = list.count { it.optionType == OptionSide.CE }
    val pe = list.count { it.optionType == OptionSide.PE }
    println("        CE=$ce PE=$pe total=${list.size}")
    report("bhavcopy counts match claim (2134, CE 1059, PE 1075)", list.size == 2134 && ce == 1059 && pe == 1075, "CE=$ce PE=$pe")
    println("        expiries (count):")
    list.groupingBy { it.expiryDate }.eachCount().toSortedMap().forEach { (e, n) -> println("          $e: $n") }
    println("        lot sizes: ${list.map { it.lotSize }.distinct()}")
    println("        trade dates: ${list.map { it.tradeDate }.distinct()}")
    println("        strike range: ${list.minOf { it.strikePrice }} .. ${list.maxOf { it.strikePrice }}")
    println("        underlyingPrice (distinct): ${list.map { it.underlyingPrice }.distinct().take(5)}")
    val zeroOi = list.count { it.openInterestUnits == 0L }
    println("        rows with zero OI: $zeroOi")

    // 2. Participant-wise OI
    val part = p.parseParticipantOiCsv(File(dir, "participant_oi.csv").readText(), date)
    report("participant OI parse", part.size == 5, "rows=${part.size} types=${part.map { it.clientType }}")
    val pro = part.firstOrNull { it.clientType == "Pro" }
    println("        Pro call-short=${pro?.optionIndexCallShort} put-short=${pro?.optionIndexPutShort}")

    // 3. Index snapshot
    val idx = p.parseIndexSnapshotCsv(File(dir, "index_close.csv").readText(), date)
    report("index snapshot parse", idx != null && idx.niftyClose == 25607.2, "close=${idx?.niftyClose} vix=${idx?.indiaVixClose}")

    // 4. Cross-check: bhavcopy underlying price vs index close
    val under = list.firstOrNull()?.underlyingPrice
    report("bhavcopy underlying equals index close", under != null && idx != null && under == idx.niftyClose,
        "bhavcopy=$under index=${idx?.niftyClose}")

    // 5. F&O volatility (real file)
    val volt = p.parseFoVolatilityCsv(File(dir, "fovolt.csv").readText(), date)
    report("FOVOLT parse (existing parser)", volt != null, if (volt == null) "returned null: NIFTY row present but volatility columns not matched" else "daily=${volt.dailyVolatility}")

    println()
    println("PROBLEMS: $problems")
    exitProcess(if (problems == 0) 0 else 1)
}
