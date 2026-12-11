import Toybox.Application;
import Toybox.Graphics;
import Toybox.Lang;
import Toybox.System;
import Toybox.WatchUi;
import Toybox.Timer;
import Toybox.Attention;

// Text is pre-wrapped into display lines at bake time, so the watch never
// measures or splits text at runtime (that tripped the watchdog). Each part
// resource is an Array<String> of lines; BookData.lineCounts gives per-part
// line counts so the page map is pure integer math.

// ---------------------------------------------------------------- app
class App extends Application.AppBase {
    var shelfIdx as Number = 0;
    // open-book state
    var bookIdx as Number = 0;
    var titleStr as String = "";
    var hasBook as Boolean = false;
    var parts as Array = [];
    var lineCounts as Array<Number> = [];
    var partIdx as Number = 0;
    var pageIdx as Number = 0;
    var partLines as Array = [];     // pre-wrapped lines of the current part
    // page map (instant, from lineCounts)
    var startPage as Array<Number> = [];
    var totalPages as Number = 0;
    var linesPerPage as Number = 6;
    var mapReady as Boolean = false;
    var firstDraw as Boolean = true;

    function initialize() { AppBase.initialize(); }
    function onStart(state) {}
    function onStop(state) {}
    function getInitialView() {
        if (BookData.count() == 0) {
            return [ new EmptyView() ];
        }
        return [ new ShelfView(), new ShelfDelegate() ];
    }

    function bookTitle() as String { return titleStr; }

    function openBook(i as Number) as Void {
        bookIdx = i;
        titleStr = BookData.title(i);
        hasBook = true;
        parts = BookData.parts(i);
        lineCounts = BookData.lineCounts(i);
        mapReady = false;
        firstDraw = true;
        partIdx = 0; pageIdx = 0;
        var pos = Storage.getValue("pos:" + bookTitle());
        if (pos != null) {
            var pa = pos as Array;
            partIdx = pa[0] as Number;
            pageIdx = pa[1] as Number;
            if (partIdx >= parts.size() || partIdx < 0) { partIdx = 0; pageIdx = 0; }
        }
        loadPart(partIdx);
    }

    function loadPart(idx as Number) as Void {
        partIdx = idx;
        var r = Application.loadResource(parts[idx]);
        partLines = (r == null) ? ([] as Array) : (r as Array);
    }

    // build the whole-book page map from per-part line counts (fast integer math)
    function buildMap() as Void {
        var per = (linesPerPage < 1) ? 1 : linesPerPage;
        var n = lineCounts.size();
        var sp = new [n] as Array<Number>;
        var acc = 0;
        for (var i = 0; i < n; i++) {
            sp[i] = acc;
            var pc = (lineCounts[i] + per - 1) / per;
            if (pc < 1) { pc = 1; }
            acc += pc;
        }
        startPage = sp;
        totalPages = acc;
        mapReady = true;
    }

    function partPages(i as Number) as Number {
        var per = (linesPerPage < 1) ? 1 : linesPerPage;
        var pc = (lineCounts[i] + per - 1) / per;
        return (pc < 1) ? 1 : pc;
    }

    function nextPage() as Void {
        if (pageIdx + 1 < partPages(partIdx)) { pageIdx++; }
        else if (partIdx + 1 < parts.size()) { loadPart(partIdx + 1); pageIdx = 0; }
        else { return; }
        savePos();
        WatchUi.requestUpdate();
    }
    function prevPage() as Void {
        if (pageIdx > 0) { pageIdx--; }
        else if (partIdx > 0) { loadPart(partIdx - 1); pageIdx = partPages(partIdx) - 1; }
        else { return; }
        savePos();
        WatchUi.requestUpdate();
    }
    function jumpChapter(c as Number) as Void {
        var cp = BookData.chapterParts(bookIdx);
        loadPart(cp[c]);
        pageIdx = 0;
        savePos();
        WatchUi.requestUpdate();
    }
    function savePos() as Void {
        if (hasBook) {
            Storage.setValue("pos:" + bookTitle(), [partIdx, pageIdx]);
        }
    }
}

function getApp() as App { return Application.getApp() as App; }

function inverted() as Boolean {
    var v = Storage.getValue("invert");
    return (v != null) && (v as Boolean);
}

function noLight() as Boolean {
    var v = Storage.getValue("nolight");
    return (v != null) && (v as Boolean);
}

// kill the backlight the keypress just triggered, when the user wants it off
function killLight() as Void {
    if (noLight() && (Attention has :backlight)) {
        try { Attention.backlight(false); } catch (e) {}
    }
}

// ---------------------------------------------------------------- empty state
class EmptyView extends WatchUi.View {
    function initialize() { View.initialize(); }
    function onUpdate(dc as Dc) as Void {
        dc.setColor(Graphics.COLOR_BLACK, Graphics.COLOR_WHITE);
        dc.clear();
        dc.drawText(dc.getWidth() / 2, dc.getHeight() / 2, Graphics.FONT_SMALL,
            "No books.", Graphics.TEXT_JUSTIFY_CENTER | Graphics.TEXT_JUSTIFY_VCENTER);
    }
}

// ---------------------------------------------------------------- shelf
class ShelfView extends WatchUi.View {
    function initialize() { View.initialize(); }
    function onUpdate(dc as Dc) as Void {
        var inv = inverted();
        var bg = inv ? Graphics.COLOR_BLACK : Graphics.COLOR_WHITE;
        var fg = inv ? Graphics.COLOR_WHITE : Graphics.COLOR_BLACK;
        dc.setColor(fg, bg);
        dc.clear();
        var w = dc.getWidth();
        dc.drawText(w / 2, 10, Graphics.FONT_TINY, "LIBRARY",
            Graphics.TEXT_JUSTIFY_CENTER | Graphics.TEXT_JUSTIFY_VCENTER);
        var sel = getApp().shelfIdx;
        var cnt = BookData.count();
        var VIS = 5;
        var start = sel - VIS / 2;
        if (start > cnt - VIS) { start = cnt - VIS; }
        if (start < 0) { start = 0; }
        var y = 38;
        for (var i = start; i < cnt && i < start + VIS; i++) {
            var mark = (i == sel) ? "> " : "   ";
            dc.drawText(w / 2, y, Graphics.FONT_XTINY, mark + BookData.title(i),
                Graphics.TEXT_JUSTIFY_CENTER | Graphics.TEXT_JUSTIFY_VCENTER);
            y += 24;
        }
        if (start > 0) { dc.drawText(w / 2, 26, Graphics.FONT_XTINY, "^", Graphics.TEXT_JUSTIFY_CENTER); }
        if (start + VIS < cnt) { dc.drawText(w / 2, dc.getHeight() - 22, Graphics.FONT_XTINY, "v", Graphics.TEXT_JUSTIFY_CENTER); }
        dc.drawText(w / 2, dc.getHeight() - 10, Graphics.FONT_XTINY, (sel + 1) + "/" + cnt + "  START",
            Graphics.TEXT_JUSTIFY_CENTER | Graphics.TEXT_JUSTIFY_VCENTER);
    }
}

class ShelfDelegate extends WatchUi.BehaviorDelegate {
    function initialize() { BehaviorDelegate.initialize(); }
    function onKey(evt) as Boolean {
        var k = evt.getKey();
        var n = BookData.count();
        var app = getApp();
        if (k == WatchUi.KEY_UP) {
            app.shelfIdx = (app.shelfIdx - 1 + n) % n; WatchUi.requestUpdate(); return true;
        } else if (k == WatchUi.KEY_DOWN) {
            app.shelfIdx = (app.shelfIdx + 1) % n; WatchUi.requestUpdate(); return true;
        } else if (k == WatchUi.KEY_ENTER || k == WatchUi.KEY_START) {
            app.openBook(app.shelfIdx);
            WatchUi.pushView(new ReaderView(), new ReaderDelegate(), WatchUi.SLIDE_LEFT);
            return true;
        }
        return false;
    }
}

// ---------------------------------------------------------------- reader
class ReaderView extends WatchUi.View {
    var font as FontType = Graphics.FONT_XTINY;
    var lineH as Number = 19;
    var topLines as Number = 2;
    var botLines as Number = 4;
    var topY as Number = 24;
    var botY as Number = 100;
    var clock as Timer.Timer?;

    function initialize() { View.initialize(); }

    function onLayout(dc as Dc) as Void {
        lineH = dc.getFontHeight(font);
        topY = 30;
        var hubTop = 74;
        var hubBot = 98;
        var bodyBot = dc.getHeight() - 14;   // room for a 3rd bottom line
        botY = hubBot + 3;                   // nudge bottom text block ~3px lower
        topLines = (hubTop - topY) / lineH;
        botLines = (bodyBot - botY) / lineH;
        if (topLines < 1) { topLines = 1; }
        if (botLines < 1) { botLines = 1; }
        var app = getApp();
        app.linesPerPage = topLines + botLines;
        app.buildMap();
        if (app.pageIdx >= app.partPages(app.partIdx)) { app.pageIdx = app.partPages(app.partIdx) - 1; }
        if (app.pageIdx < 0) { app.pageIdx = 0; }
    }

    function onShow() as Void {
        try { setClockHandPosition({ :clockState => WatchUi.ANALOG_CLOCK_STATE_RESTING }); } catch (e) {}
        clock = new Timer.Timer();
        clock.start(method(:tick), 20000, true);
    }
    function onHide() as Void {
        if (clock != null) { clock.stop(); clock = null; }
        try { setClockHandPosition({ :clockState => WatchUi.ANALOG_CLOCK_STATE_SYSTEM_TIME }); } catch (e) {}
        getApp().savePos();
    }
    function tick() as Void { WatchUi.requestUpdate(); }

    function onUpdate(dc as Dc) as Void {
        var app = getApp();
        var inv = inverted();
        var bg = inv ? Graphics.COLOR_BLACK : Graphics.COLOR_WHITE;
        var fg = inv ? Graphics.COLOR_WHITE : Graphics.COLOR_BLACK;
        dc.setColor(fg, bg);
        dc.clear();
        var w = dc.getWidth();
        if (!app.mapReady) { app.buildMap(); }
        var per = app.linesPerPage;

        if (app.firstDraw) {
            app.firstDraw = false;
            var st = System.getSystemStats();
            System.println("MEM used=" + st.usedMemory + " total=" + st.totalMemory + " free=" + st.freeMemory);
        }

        // header: one compact, centered line  time  batt%  page/total  %
        var ct = System.getClockTime();
        var h = ct.hour;
        if (!System.getDeviceSettings().is24Hour) { h = h % 12; if (h == 0) { h = 12; } }
        var bat = System.getSystemStats().battery;
        var pg = app.startPage[app.partIdx] + app.pageIdx + 1;
        var pctp = (app.totalPages > 0) ? (pg * 100) / app.totalPages : 0;
        var hdr = h.format("%02d") + ":" + ct.min.format("%02d") + "  "
            + bat.format("%d") + "%  " + pg.toString() + "/" + app.totalPages.toString()
            + "  " + pctp.format("%d") + "%";
        dc.drawText(w / 2, 15, Graphics.FONT_XTINY, hdr,
            Graphics.TEXT_JUSTIFY_CENTER | Graphics.TEXT_JUSTIFY_VCENTER);

        // body: current page's slice of pre-wrapped lines, split around the hub
        var base = app.pageIdx * per;
        var lx = 26;                 // left margin keeps the ~120px column centered
        var y = topY;
        for (var j = 0; j < per; j++) {
            var li = base + j;
            if (li >= app.partLines.size()) { break; }
            if (j == topLines) { y = botY; }
            dc.drawText(lx, y, font, app.partLines[li] as String, Graphics.TEXT_JUSTIFY_LEFT);
            y += lineH;
        }
        killLight();
    }
}

class ReaderDelegate extends WatchUi.BehaviorDelegate {
    function initialize() { BehaviorDelegate.initialize(); }
    function onKey(evt) as Boolean {
        killLight();                 // extinguish the keypress backlight ASAP
        var k = evt.getKey();
        var app = getApp();
        if (k == WatchUi.KEY_DOWN) { app.nextPage(); return true; }
        if (k == WatchUi.KEY_UP)   { app.prevPage(); return true; }
        if (k == WatchUi.KEY_ENTER || k == WatchUi.KEY_START) {
            WatchUi.pushView(new MainMenu(), new MainMenuDelegate(), WatchUi.SLIDE_UP);
            return true;
        }
        return false;
    }
    function onBack() as Boolean { app_popToShelf(); return true; }
}

function app_popToShelf() as Void {
    getApp().savePos();
    WatchUi.popView(WatchUi.SLIDE_RIGHT);
}
