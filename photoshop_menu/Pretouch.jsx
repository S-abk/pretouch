// The Pretouch entry in Photoshop's File > Scripts menu. "Add to Photoshop.bat"
// copies this file there and notes where the Pretouch folder is.
#target photoshop

(function () {
    var note = new File(Folder.userData + "/Pretouch/folder.txt");
    note.encoding = "UTF-8";
    var folder = "";
    if (note.open("r")) {
        folder = note.readln();
        note.close();
    }
    var script = new File(folder + "/Pretouch.jsx");
    if (!folder || !script.exists) {
        alert("Pretouch has moved. Run \"Add to Photoshop.bat\" in the Pretouch folder again.");
        return;
    }
    $.evalFile(script);
})();
