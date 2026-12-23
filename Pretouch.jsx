// Pretouch for Photoshop: retouches the open photo and adds the result as a
// layer group (Healing, Skin smoothing, Dodge and burn). Run the setup file first.
#target photoshop

var SMOOTHING = 0.7;    // 0 to 1
var DODGE_BURN = 0.45;  // 0 to 1
var LONGEST_WAIT = 15;  // minutes

var LAYERS = [
    { file: "1_healing.tif", name: "Healing" },
    { file: "2_smoothing.tif", name: "Skin smoothing" },
    { file: "3_dodge_burn.tif", name: "Dodge and burn", softLight: true }
];

function quote(path) { return '"' + path.fsName + '"'; }

function saveFlatCopy(doc, target) {
    var copy = doc.duplicate("pretouch copy", true);
    copy.flatten();
    var options = new TiffSaveOptions();
    options.imageCompression = TIFFEncoding.NONE;
    options.layers = false;
    options.alphaChannels = false;
    options.embedColorProfile = true;
    copy.saveAs(target, options, true, Extension.LOWERCASE);
    copy.close(SaveOptions.DONOTSAVECHANGES);
}

function showMessage() {
    var window = new Window("palette", "Pretouch");
    window.margins = 24;
    window.add("statictext", undefined, "Retouching. This takes about half a minute.");
    window.show();
    window.update();
    return window;
}

function startWithoutWindow(command, work) {
    // Photoshop opens a command window for every system call. This one only
    // starts the work and closes, and done.txt appears when the work ends.
    var script = new File(work + "/run.bat");
    script.encoding = "UTF-8";
    script.lineFeed = "Windows";
    script.open("w");
    script.writeln("@echo off");
    script.writeln("chcp 65001 >nul");
    script.writeln('start "" ' + command);
    script.close();
    app.system(quote(script));

    var done = new File(work + "/done.txt");
    for (var waited = 0; !done.exists; waited += 0.25) {
        if (waited > LONGEST_WAIT * 60) { throw new Error("It took longer than " + LONGEST_WAIT + " minutes."); }
        $.sleep(250);
    }
}

function runPretouch(home, work) {
    var windows = $.os.toLowerCase().indexOf("windows") >= 0;
    var python = new File(home.fsName + (windows ? "\\venv\\Scripts\\pythonw.exe" : "/venv/bin/python"));
    if (!python.exists) {
        throw new Error("Run " + (windows ? "setup_windows.bat" : "setup_mac.command") +
            " in the pretouch folder first.");
    }
    var command = [quote(python), quote(new File(home + "/photoshop_run.py")), quote(work),
        SMOOTHING, DODGE_BURN].join(" ");
    var message = showMessage();
    try {
        if (windows) { startWithoutWindow(command, work); }
        else { app.system(command); }
    } finally {
        message.close();
    }

    var log = new File(work + "/log.txt");
    for (var i = 0; i < LAYERS.length; i++) {
        if (!new File(work + "/" + LAYERS[i].file).exists) {
            log.encoding = "UTF-8";
            log.open("r");
            var lines = log.read().split("\n"), problem = "";
            log.close();
            for (var j = 0; j < lines.length; j++) {  // leave out the libraries' own chatter
                if (!/^(INFO|WARNING|[IW]\d{4})/.test(lines[j])) { problem += lines[j] + "\n"; }
            }
            throw new Error(problem.slice(-600) || "Pretouch did not finish.");
        }
    }
}

function addLayers(doc, work) {
    app.activeDocument = doc;
    doc.activeLayer = doc.layers[0];
    var group = doc.layerSets.add();
    group.name = "Pretouch";
    var below = null;
    for (var i = 0; i < LAYERS.length; i++) {
        var source = app.open(new File(work + "/" + LAYERS[i].file));
        var layer = source.activeLayer.duplicate(doc, ElementPlacement.PLACEATBEGINNING);
        source.close(SaveOptions.DONOTSAVECHANGES);
        app.activeDocument = doc;
        layer.name = LAYERS[i].name;
        if (LAYERS[i].softLight) { layer.blendMode = BlendMode.SOFTLIGHT; }
        if (below) { layer.move(below, ElementPlacement.PLACEBEFORE); }
        else { layer.move(group, ElementPlacement.INSIDE); }
        below = layer;
    }
}

function main() {
    if (!app.documents.length) { alert("Open a photo first."); return; }
    var doc = app.activeDocument;
    if (doc.mode !== DocumentMode.RGB || doc.bitsPerChannel === BitsPerChannelType.THIRTYTWO) {
        alert("Pretouch needs an RGB photo in 8 or 16 bits per channel.");
        return;
    }
    var home = new File($.fileName).parent;
    var work = new Folder(Folder.temp + "/pretouch_" + new Date().getTime());
    var dialogs = app.displayDialogs;
    app.displayDialogs = DialogModes.NO;
    try {
        work.create();
        saveFlatCopy(doc, new File(work + "/photo.tif"));
        runPretouch(home, work);
        addLayers(doc, work);
    } catch (error) {
        alert("Pretouch could not finish.\n\n" + error.message);
    } finally {
        app.displayDialogs = dialogs;
        var files = work.getFiles();
        for (var i = 0; i < files.length; i++) { files[i].remove(); }
        work.remove();
    }
}

main();
