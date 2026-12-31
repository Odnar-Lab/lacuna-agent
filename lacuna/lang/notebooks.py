"""Englische Übersetzungen für die Verbindung zu Lacuna Notes."""

EN = {
    "{0} (gibt es nicht)": "{0} (does not exist)",
    "Zusätzlich freigegeben, hier arbeitest du direkt mit vollem Pfad: {0}":
        "Also shared with you, work there directly using the full path: {0}",
    "Lacuna Notes: Es ist kein Notizbuch freigegeben. Soll in einem gearbeitet werden, suche nicht danach, "
    "sondern antworte: „Öffne links Agenten, wähle {0} und klicke beim Notizbuch auf Freigeben.“":
        "Lacuna Notes: No notebook is shared. If asked to work in one, do not search for it, answer: "
        "“Open Agents on the left, choose {0} and click Share next to the notebook.”",
    "Diesen Ordner oder diese Datei gibt es nicht: {0}. Gib den vollständigen Pfad an.":
        "This folder or file does not exist: {0}. Enter the full path.",
    "LACUNA NOTES: Freigegebene Notizbücher: {0}\n"
    "Arbeite darin nur mit list_dir, search_files, read_file, write_file und edit_file, nie mit Befehlen. Suche nicht nach "
    "dem Programm oder seinen Einstellungen. Lacuna Notes zeigt Änderungen nach wenigen Sekunden von selbst.\n"
    "- Eine Seite ist eine Datei .md und beginnt mit „# Titel“. Eine Unterseite von Projekt.md liegt in Projekt/Name.md.\n"
    "- Link auf eine Seite: [[Name]] (Dateiname ohne .md). Tag: #wort. Verlinke nur Seiten, die es als Datei gibt, das Board ist keine Seite.\n"
    "- Aufgabe: „- [ ] Text“, erledigt „- [x] Text“. Dahinter möglich: [d: JJJJ-MM-TT] als Termin, [g: klein], "
    "[g: mittel] oder [g: groß] als Größe.\n"
    "- Aufgabenordner sind Seiten unter Aufgaben/, zum Beispiel Aufgaben/Als Nächstes.md.\n"
    "- Projektboard: Datei Boards/Fahrplan.board.json in genau diesem Aufbau:\n"
    "{2}\n"
    "  Die erste Spalte steht bei x 40, jede weitere 320 weiter rechts. Karten haben x der Spalte plus 25, die erste y 90, "
    "jede weitere 140 tiefer. Ein Eintrag in links heißt „erst from, dann to“. core ist der Aufgabentext ohne die Angaben in "
    "eckigen Klammern, page die Seite als Ordner:Name, line die Zeilennummer ab 0.\n"
    "Lies eine Datei, bevor du sie änderst, und lösche nichts, was schon dasteht. Die Datei {1} und Ordner, die mit einem "
    "Punkt beginnen, änderst du nicht.":
        "LACUNA NOTES: Shared notebooks: {0}\n"
        "Work in them only with list_dir, search_files, read_file, write_file and edit_file, never with commands. Do not look "
        "for the program or its settings. Lacuna Notes shows changes by itself after a few seconds.\n"
        "- A page is a .md file and starts with “# Title”. A subpage of Project.md lives in Project/Name.md.\n"
        "- Link to a page: [[Name]] (file name without .md). Tag: #word. Link only to pages that exist as a file, the board is not a page.\n"
        "- Task: “- [ ] text”, done “- [x] text”. Optionally followed by [d: YYYY-MM-DD] as due date and [g: klein], "
        "[g: mittel] or [g: groß] as size (small, medium, large; keep these German words).\n"
        "- Task folders are pages under Aufgaben/, for example Aufgaben/Next.md.\n"
        "- Project board: file Boards/Plan.board.json with exactly this structure:\n"
        "{2}\n"
        "  The first column is at x 40, each further one 320 to the right. Cards use the column x plus 25, the first y 90, "
        "each further one 140 lower. An entry in links means “first from, then to”. core is the task text without the "
        "square-bracket marks, page is the page as Folder:Name, line is the line number starting at 0.\n"
        "Read a file before changing it and delete nothing that is already there. Do not change the file {1} or folders "
        "starting with a dot.",
}
