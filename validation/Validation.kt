import com.nifty.sellerfootprint.data.NseReportParsers
import com.nifty.sellerfootprint.data.TempStorageManager
import com.nifty.sellerfootprint.data.TradingCalendarEngine
import com.nifty.sellerfootprint.data.TradingCalendarEngine.DateValidationResult
import com.nifty.sellerfootprint.model.OptionSide
import java.io.ByteArrayInputStream
import java.io.ByteArrayOutputStream
import java.io.File
import java.time.LocalDate
import java.util.zip.ZipEntry
import java.util.zip.ZipOutputStream
import kotlin.system.exitProcess

var passed = 0
var failed = 0
val findings = mutableListOf<String>()

fun check(name: String, ok: Boolean, detail: String = "") {
    if (ok) { passed++; println("PASS    $name") }
    else { failed++; println("FAIL    $name  $detail") }
}

fun finding(name: String, observed: String) {
    findings.add("$name -> $observed")
    println("FINDING $name -> $observed")
}

fun zipWith(vararg entries: Pair<String, String>): ByteArray {
    val bos = ByteArrayOutputStream()
    ZipOutputStream(bos).use { z ->
        for ((name, body) in entries) {
            z.putNextEntry(ZipEntry(name))
            z.write(body.toByteArray(Charsets.UTF_8))
            z.closeEntry()
        }
    }
    return bos.toByteArray()
}

// 34-column UDiFF F&O bhavcopy row, column positions as in the project's test fixture
fun udiffRow(tradDt: String, sym: String, instr: String, xpry: String, strike: String,
             opt: String, oi: Long, doi: Long, lot: Int = 65): String {
    val c = MutableList(34) { "" }
    c[0] = tradDt; c[1] = tradDt; c[2] = "FO"; c[3] = "NSE"; c[4] = instr; c[5] = "101"
    c[7] = sym; c[9] = xpry; c[10] = xpry; c[11] = strike; c[12] = opt
    c[13] = "$sym $strike $opt"; c[14] = "85.0"; c[15] = "92.0"; c[16] = "68.0"
    c[17] = "70.0"; c[18] = "70.0"; c[19] = "88.0"; c[20] = "24150.5"; c[21] = "70.0"
    c[22] = oi.toString(); c[23] = doi.toString(); c[24] = "1300000"; c[25] = "91000000"
    c[26] = "4000"; c[27] = "F1"; c[28] = lot.toString()
    return c.joinToString(",")
}

val UDIFF_HEADER = "TradDt,BizDt,Sgmt,Src,FinInstrmTp,FinInstrmId,ISIN,TckrSymb,SctySrs,XpryDt,FininstrmActlXpryDt,StrkPric,OptnTp,FinInstrmNm,OpnPric,HghPric,LwPric,ClsPric,LastPric,PrvsClsgPric,UndrlygPric,SttlmPric,OpnIntrst,ChngInOpnIntrst,TtlTradgVol,TtlTrfVal,TtlNbOfTxsExctd,SsnId,NewBrdLotQty,Rmks,Rsvd1,Rsvd2,Rsvd3,Rsvd4"

fun main() {
    val tradeDate = LocalDate.of(2026, 3, 9)
    val p = NseReportParsers

    // ---------- A. ZIP extraction ----------
    val goodZip = zipWith("BhavCopy_NSE_FO_0_0_0_20260309_F_0000.csv" to "$UDIFF_HEADER\n" + udiffRow("2026-03-09", "NIFTY", "IDO", "2026-03-10", "24000", "PE", 650000, 130000))
    val ex = p.extractCsvFromZip(ByteArrayInputStream(goodZip))
    check("A1 ZIP with one CSV extracts", ex.isSuccess && ex.getOrThrow().contains("TckrSymb"))
    check("A2 ZIP without a CSV is rejected", p.extractCsvFromZip(ByteArrayInputStream(zipWith("note.txt" to "hi"))).isFailure)
    check("A3 ZIP with empty CSV is rejected", p.extractCsvFromZip(ByteArrayInputStream(zipWith("x.csv" to "   "))).isFailure)
    check("A4 HTML payload (not a ZIP) is rejected", p.extractCsvFromZip(ByteArrayInputStream("<html>404</html>".toByteArray())).isFailure)

    // ---------- B. UDiFF bhavcopy parsing ----------
    val udiffCsv = "\uFEFF" + UDIFF_HEADER + "\n" +
        udiffRow("2026-03-09", "NIFTY", "IDO", "2026-03-10", "24000", "PE", 650000, 130000) + "\n" +
        udiffRow("2026-03-09", "NIFTY", "IDO", "2026-03-10", "24300", "CE", 780000, 195000) + "\n" +
        udiffRow("2026-03-09", "BANKNIFTY", "IDO", "2026-03-11", "51000", "CE", 300000, 50000) + "\n" +
        udiffRow("2026-03-09", "NIFTY", "IDF", "2026-03-31", "0", "", 900000, 1000) + "\n" +
        udiffRow("2026-03-06", "NIFTY", "IDO", "2026-03-10", "24100", "CE", 1, 1)
    val udiff = p.parseFoBhavcopyCsv(udiffCsv, tradeDate)
    check("B1 UDiFF parses with BOM and keeps only NIFTY CE/PE for the trade date",
        udiff.isSuccess && udiff.getOrThrow().size == 2, udiff.exceptionOrNull()?.message ?: "size=${udiff.getOrNull()?.size}")
    val pe = udiff.getOrThrow().first()
    check("B2 strike and option side", pe.strikePrice == 24000.0 && pe.optionType == OptionSide.PE)
    check("B3 expiry date parsed", pe.expiryDate == LocalDate.of(2026, 3, 10))
    check("B4 OI converted to lots (650000 / 65)", pe.openInterestLots == 10000.0, "got ${pe.openInterestLots}")
    check("B5 change in OI converted to lots (130000 / 65)", pe.changeInOiLots == 2000.0, "got ${pe.changeInOiLots}")
    check("B6 HTML payload rejected by bhavcopy parser", p.parseFoBhavcopyCsv("<!DOCTYPE html><html>", tradeDate).isFailure)
    check("B7 unknown schema rejected", p.parseFoBhavcopyCsv("Foo,Bar\n1,2\n3,4", tradeDate).isFailure)
    check("B8 file with only other-date rows is rejected", p.parseFoBhavcopyCsv(
        UDIFF_HEADER + "\n" + udiffRow("2026-03-06", "NIFTY", "IDO", "2026-03-10", "24100", "CE", 1, 1), tradeDate).isFailure)

    // ---------- C. Legacy bhavcopy parsing ----------
    val legacyCsv = "INSTRUMENT,SYMBOL,EXPIRY_DT,STRIKE_PR,OPTION_TYP,OPEN,HIGH,LOW,CLOSE,SETTLE_PR,CONTRACTS,VAL_INLAKH,OPEN_INT,CHG_IN_OI,TIMESTAMP\n" +
        "OPTIDX,NIFTY,26-MAR-2026,24000,PE,85,92,68,70,70,10000,1200.5,650000,130000,09-MAR-2026\n" +
        "OPTIDX,NIFTY,26-MAR-2026,24300,CE,78,84,60,62,62,12000,1450,780000,195000,09-MAR-2026\n"
    val legacy = p.parseFoBhavcopyCsv(legacyCsv, tradeDate)
    check("C1 legacy schema parses 2 NIFTY rows", legacy.isSuccess && legacy.getOrThrow().size == 2, legacy.exceptionOrNull()?.message ?: "")
    check("C2 legacy lot size is hard-coded 65", legacy.getOrThrow().all { it.lotSize == 65 })
    check("C3 legacy underlying price is 0 (must come from index file)", legacy.getOrThrow().all { it.underlyingPrice == 0.0 })

    // ---------- D. Participant-wise OI ----------
    val participantCsv = """
        Participant wise Open Interest (as on 09-Mar-2026)
        Client Type,Future Index Long,Future Index Short,Future Stock Long,Future Stock Short,Option Index Call Long,Option Index Put Long,Option Index Call Short,Option Index Put Short,Option Stock Call Long,Option Stock Put Long,Option Stock Call Short,Option Stock Put Short,Total Long Contracts,Total Short Contracts
        Client,100,120,200,180,1500000,1400000,1350000,1250000,0,0,0,0,3200300,2900300
        FII,80,90,150,140,450000,520000,490000,560000,0,0,0,0,1050230,1140230
        Pro,50,45,90,95,620000,580000,760000,790000,0,0,0,0,1250140,1595140
    """.trimIndent()
    val pList = p.parseParticipantOiCsv(participantCsv, tradeDate)
    check("D1 participant rows parsed past title line", pList.size == 3, "size=${pList.size}")
    check("D2 Pro call-short value", pList.firstOrNull { it.clientType == "Pro" }?.optionIndexCallShort == 760000L)

    // ---------- E. Index snapshot ----------
    val indexCsv = """
        Index Name,Index Date,Open Index Value,High Index Value,Low Index Value,Closing Index Value,Points Change,Change(%)
        Nifty 50,09-Mar-2026,24100.2,24220.5,24050.8,24150.5,50.3,0.21
        India VIX,09-Mar-2026,13.2,13.9,13.0,13.5,-0.2,-1.5
    """.trimIndent()
    val idx = p.parseIndexSnapshotCsv(indexCsv, tradeDate)
    check("E1 Nifty 50 OHLC + VIX parsed", idx != null && idx.niftyClose == 24150.5 && idx.niftyHigh == 24220.5 && idx.indiaVixClose == 13.5)
    check("E2 non-NSE payload rejected", p.parseIndexSnapshotCsv("<html>", tradeDate) == null)

    // ---------- F. F&O volatility (fixture uses the header names the parser expects) ----------
    val voltCsv = "Date,Symbol,Underlying Close Price (A),Current Day Underlying Daily Volatility (E),Applicable Annualised Volatility (F) = E * SQRT(365),Remarks\n09-Mar-2026,NIFTY,24150.5,0.0112,0.2137,\n"
    val volt = p.parseFoVolatilityCsv(voltCsv, tradeDate)
    check("F1 NIFTY volatility parsed (self-consistent fixture only)", volt != null && volt.dailyVolatility == 0.0112)

    // ---------- G. Flexible date parsing ----------
    check("G1 yyyy-MM-dd", p.parseFlexibleDate("2026-03-10") == LocalDate.of(2026, 3, 10))
    check("G2 dd-MMM-yyyy", p.parseFlexibleDate("10-Mar-2026") == LocalDate.of(2026, 3, 10))
    check("G3 dd-MM-yyyy is day-first", p.parseFlexibleDate("03-12-2026") == LocalDate.of(2026, 12, 3), "got ${p.parseFlexibleDate("03-12-2026")}")
    check("G4 dd/MM/yyyy", p.parseFlexibleDate("10/03/2026") == LocalDate.of(2026, 3, 10))
    check("G5 quoted date", p.parseFlexibleDate("\"2026-03-10\"") == LocalDate.of(2026, 3, 10))
    check("G6 garbage returns null", p.parseFlexibleDate("not a date") == null)

    // ---------- H. CSV splitting ----------
    check("H1 quoted comma stays one field", p.splitCsvLine("a,\"b,c\",d") == listOf("a", "b,c", "d"))

    // ---------- I. Temporary storage ----------
    val root = File(System.getProperty("java.io.tmpdir"), "nse-validation-${System.nanoTime()}").apply { mkdirs() }
    val store = TempStorageManager(root)
    store.saveSessionReport(tradeDate, TempStorageManager.BHAVCOPY_FILE, udiffCsv)
    check("I1 save then read round-trips", store.readSessionReportIfCached(tradeDate, TempStorageManager.BHAVCOPY_FILE) == udiffCsv)
    val del = store.deleteAllTemporaryReports()
    check("I2 delete removes only temp reports", del.success && del.deletedFiles == 1 && store.readSessionReportIfCached(tradeDate, TempStorageManager.BHAVCOPY_FILE) == null)

    // Cache-poisoning check: the repository saves the bhavcopy BEFORE parsing it.
    val unknownSchema = "Foo,Bar\n1,2\n"
    store.saveSessionReport(tradeDate, TempStorageManager.BHAVCOPY_FILE, unknownSchema)
    val parseFails = p.parseFoBhavcopyCsv(unknownSchema, tradeDate).isFailure
    val stillCached = store.readSessionReportIfCached(tradeDate, TempStorageManager.BHAVCOPY_FILE) != null
    if (parseFails && stillCached) {
        finding("I3 cache trusts unparseable file", "bad CSV stays cached; later runs skip re-download until the user deletes temp files")
    } else {
        check("I3 cache rejects unparseable file", false, "parseFails=$parseFails stillCached=$stillCached")
    }
    store.deleteAllTemporaryReports()
    root.deleteRecursively()

    // ---------- J. Trading calendar ----------
    val today = LocalDate.of(2026, 12, 2)
    check("J1 Saturday rejected", TradingCalendarEngine.validateTradingDate(LocalDate.of(2026, 3, 7), today) is DateValidationResult.Invalid)
    check("J2 listed holiday rejected (Holi 2026-03-03)", TradingCalendarEngine.validateTradingDate(LocalDate.of(2026, 3, 3), today) is DateValidationResult.Invalid)
    check("J3 normal Monday accepted", TradingCalendarEngine.validateTradingDate(LocalDate.of(2026, 3, 9), today) is DateValidationResult.Valid)
    check("J4 future date rejected", TradingCalendarEngine.validateTradingDate(LocalDate.of(2026, 12, 3), today) is DateValidationResult.Invalid)
    val back = TradingCalendarEngine.generateCandidateBackwardSessions(LocalDate.of(2026, 3, 9), 5)
    check("J5 backward candidates are chronological weekdays", back.size == 5 && back.last() == LocalDate.of(2026, 3, 9) && back.all { it.dayOfWeek.value <= 5 })
    val republicDay2027 = TradingCalendarEngine.validateTradingDate(LocalDate.of(2027, 1, 26), LocalDate.of(2027, 2, 1))
    if (republicDay2027 is DateValidationResult.Valid) {
        finding("J6 holiday table ends in 2026", "2027-01-26 (Republic Day, a weekday) is accepted as a trading day")
    } else {
        check("J6 2027 holiday handled", false, "unexpected: $republicDay2027")
    }

    println()
    println("RESULT: $passed passed, $failed failed, ${findings.size} findings")
    findings.forEach { println("  - $it") }
    exitProcess(if (failed == 0) 0 else 1)
}
