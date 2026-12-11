import Toybox.Lang;
import Toybox.WatchUi;
import Toybox.Graphics;
import Toybox.Attention;

class MainMenu extends WatchUi.Menu2 {
    function initialize() {
        Menu2.initialize({ :title => "Menu" });
        addItem(new WatchUi.MenuItem("Chapters", null, :chapters, {}));
        addItem(new WatchUi.MenuItem("Colors",
            inverted() ? "Dark" : "Light", :colors, {}));
        addItem(new WatchUi.MenuItem("Backlight",
            noLight() ? "Off" : "On", :light, {}));
        addItem(new WatchUi.MenuItem("Backlight note",
            "App can't block 1st flash - set watch Keys=Off", :lighttip, {}));
        addItem(new WatchUi.MenuItem("Library", null, :shelf, {}));
    }
}

class MainMenuDelegate extends WatchUi.Menu2InputDelegate {
    function initialize() { Menu2InputDelegate.initialize(); }
    function onSelect(item as WatchUi.MenuItem) as Void {
        var id = item.getId();
        if (id == :chapters) {
            WatchUi.pushView(new ChapterMenu(), new ChapterMenuDelegate(), WatchUi.SLIDE_LEFT);
        } else if (id == :colors) {
            var nv = !inverted();
            Application.Storage.setValue("invert", nv);
            item.setSubLabel(nv ? "Dark" : "Light");
            WatchUi.requestUpdate();
        } else if (id == :light) {
            var nv = !noLight();
            Application.Storage.setValue("nolight", nv);
            item.setSubLabel(nv ? "Off" : "On");
            if (nv && (Attention has :backlight)) {
                try { Attention.backlight(false); } catch (e) {}
            }
            WatchUi.requestUpdate();
        } else if (id == :shelf) {
            WatchUi.popView(WatchUi.SLIDE_DOWN);  // menu -> reader
            app_popToShelf();                     // reader -> shelf (saves pos)
        }
    }
    function onBack() as Void { WatchUi.popView(WatchUi.SLIDE_DOWN); }
}

class ChapterMenu extends WatchUi.Menu2 {
    function initialize() {
        Menu2.initialize({ :title => "Chapters" });
        var names = BookData.chapters(getApp().bookIdx);
        for (var i = 0; i < names.size(); i++) {
            addItem(new WatchUi.MenuItem(names[i], null, i, {}));
        }
    }
}

class ChapterMenuDelegate extends WatchUi.Menu2InputDelegate {
    function initialize() { Menu2InputDelegate.initialize(); }
    function onSelect(item as WatchUi.MenuItem) as Void {
        getApp().jumpChapter(item.getId() as Number);
        WatchUi.popView(WatchUi.SLIDE_DOWN);  // chapter menu -> main menu
        WatchUi.popView(WatchUi.SLIDE_DOWN);  // main menu -> reader
    }
    function onBack() as Void { WatchUi.popView(WatchUi.SLIDE_DOWN); }
}
