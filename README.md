# MERP – ERP for a metal manufacturing company

Streamlit dashboard + Neon (PostgreSQL).

## Workflow modelled
`Job` → many `Tasks` → each task goes to a `Department` → `Operators` use `Raw materials`
within a `Time frame` (start / due date).

## Roles
| Role | Can do |
|---|---|
| admin | everything: employees, departments, materials, jobs/tasks |
| supervisor | create jobs/tasks, assign operators, manage materials, overview |
| operator | sees only tasks assigned to them + unassigned tasks in their departments (can claim); start / block / complete |

Completing a task records the material actually used and takes it out of stock through the stock ledger (see *Stock ledger* below).
A job's status is derived automatically from its tasks.

## Accounts (admin only)
The **Accounts** page (menu: Settings > Accounts) gives the admin the same account options as the admin in NestoCAM:
- a table of every account: role, department, status (Active / Switched off / Locked / Must choose a new password), assigned tasks, created, last sign-in;
- **switch an account off / activate it** (a switched-off account cannot sign in and is signed out on every device; you cannot switch yourself off);
- **unlock** an account that was locked after wrong passwords (it unlocks by itself, see *Sign-in and sessions*);
- **set a new password**: the person must choose their own at the next sign-in (passwords are stored only as bcrypt hashes, nobody can read them);
- **change name, role and department** (not your own role, so there is always an admin);
- **add an account** (button *Add account*): an **office account** for a manager or another administrator who signs in to monitor the app and is not a person of the shop floor. The admin types the full name, username, e-mail, designation (position), role (Administrator, or Supervisor: jobs, tasks and materials but no Setups or Accounts) and a password; by default the person has to choose their own password at the first sign-in. Office accounts have no department, are not assigned to tasks and are not listed under Employees (Setups > Employees, the Employees page and the task assignment lists show shop-floor people only). E-mail and designation can be changed later in the same page;
- **delete an account** after a second question (task assignments go with it; not your own account).

In Setups > Employees an employee has the full name, role and the **departments** the person works in (one or several; plus the initial password when the person is added); every later password change, switching off, unlocking and deleting is on the Accounts page only.

Unlike NestoCAM, nobody registers on their own in MERP: the sign-in page has no create-account button, and every account is added by an administrator (shop-floor people in Setups > Employees, office accounts on the Accounts page), so there is no approval step. The e-mail is only stored (MERP sends no e-mail) and there is no G-code switch.
Sign-in records the last sign-in and locks an account after wrong passwords (see *Sign-in and sessions*). New columns on `employees` (`must_change`,
`failed_attempts`, `locked_until`, `last_login`) are added automatically at the next start.

## Manufacturing steps (J, L, B, R, M, F, T, P, W, N, and C, K)
Every part, sub-assembly and assembly goes through steps, and each step is a letter. They start as **J** water jet, **L** laser, **B** beam cut (plasma), **R** router, **M** machining, **F** finishing, **T** patina,
**P** painting, **W** welding, **N** fitting. The list is in **Setups > Steps** (table `process_steps`, migration 010): an administrator can add a step (one or two letters, A to Z; migration 016 lifted the old one-letter limit), rename it, **change its letter** (on the step's own page: the routes of parts, tasks, counts, cutting rules, labels and station assignments all follow the new letter; a label already printed keeps the old letter on paper; the new letter must be one free letter A to Z) or switch it off; a step is never deleted.
- **The route of an item:** in a scope's list press **Edit steps** (next to *Edit tree*). It shows the tree with the step letters under every item. **Click the letters in the order of the work**: L then M means laser first, then machining. A chosen letter shows its
  place (L¹ M²); clicking it again takes it out and the others keep their order. The table view shows the route as chips (*L M F*) and, once work is counted, the pieces counted at each step (green when a step reached what is needed); the tree editor shows the route as a small tag.
  A route cannot change while pieces are counted *through* its steps (take those counts back first; its letters are greyed out). Table `item_steps`.
  - **Nothing waits for the database while you click.** The whole steps editor is one Streamlit fragment that gets everything it needs when it opens: a letter, a tick, *All parts*, *Untick all* and *Apply* only rerun that fragment, from a draft kept in the session, with no database read (about 0.3 s, no fade).
    A line with an unsaved change has a yellow mark. **Save changes** (top of the editor) writes all the drafts together (all or none: one refused item, say one that became locked meanwhile, stops the whole save and the message says which, and the drafts are kept) and goes back to the table;
    **Discard changes** forgets them and goes back. The only database work is the save, and the load when the editor opens.
  - **Leaving with unsaved changes asks first:** closing or reloading the tab, or pressing a link of the app (the menu, the bottom bar), shows *You have step changes that are not saved. Leave without saving?* (a small script in the page looks for the yellow marks). The browser's Back button cannot be intercepted;
    the drafts stay in the session, so coming back to the scope's steps shows them again (unless the page was reloaded).
  - **The same steps for several items:** the bar *Same steps for several items* at the top of the editor: tick the box beside each item (or **All parts / All sub-assemblies / All assemblies**, **Untick all**), click the letters in the bar in the order of the work, and press **Apply to the ticked items**.
    That puts the route in the draft of every ticked item (an item that is locked is skipped, and the message says how many); an empty bar clears their steps. Press **Save changes** to keep it. An item listed in two places is ticked and set where it is listed first.
- **The step of a task:** the Add task and Edit task boxes have a **Step**; it starts from the department when its name fits (a department called *Laser* suggests **L**). The step shows as a dark letter beside the task name, and cannot change once pieces are counted on the task.
  A note appears when the task makes an item whose route does not include the task's step.
- **What counts as made:** a piece counted at a task whose step is in the item's route but **not its last step** is *through its step*, not *made* (ledger kind `step`, with the step stored on the row). Only the last step of the route makes it **made**,
  so it is only then in stock, in the Parts, Sub-assemblies and Assemblies tabs and in the needed-versus-made counts; an item with no route (or a task with no step) counts as made right away, as before. A part routed L then M that the laser task counts 10 of and the machining task counts 9 of is **9 made**, not 19.
  **Materials lists the pieces that are between steps too:** the Parts, Sub-assemblies and Assemblies tabs have an **In process** column (pieces counted at a step and not yet at the next one, with the steps they were counted at, for example *L 10 · M 4*), and an item with pieces only in process is listed with the status *In process* and 0 in stock.
  Finishing, undoing a count, taking back a task's counts, reopening, deleting a task and voiding a label all work on both kinds, and taking back pieces that are still on their route does not change the stock.
- **A task that was not set to make any part:** its Finish box has a **Parts this task made** list (the parts of its scope, only those of a higher level than what it uses) with a quantity for each (starting from what the scope still needs). Pressing *Mark as done* adds the chosen parts to what the task makes and counts them as made in the same step, so they reach Materials; a rule that is broken (another scope, or a part the task also uses) refuses the whole finish. Before, such a task finished without adding anything and nobody was told. A task with no scope has no list (`complete_task(..., extra_outputs=...)`).
- **The label prints the step:** the skid label has the step letter in a large box beside the job number (black letter on white, with a black frame) (with the step's name under it). The Print barcode dialog has a **Step** box that starts as the task's step (it can be changed or cleared); the step is kept with the label
  (`skids.step`), shown in **Materials > Labels** and on a reprint. A label without a step prints as before.

## Barcode label for a skid
When an operator presses **Mark as done** (My work, or the job page), the page offers **Print barcode** (or *Not now*). A finished task also has a
**Print barcode** button on its job, so a label can be printed again later. The button opens a dialog:
- it is filled in with the job number, project name, the task, the department and the employee who finished the task (each can be changed
  for this label); the part numbers are typed in (one per line or separated by commas) - how they will be chosen comes later;
- **Make the label** gives the skid its barcode (SK000001, SK000002 ...; Code 128, which every scanner reads), keeps the skid with its part numbers
  (table `skids`: code, job, task, part numbers, who, when) and shows the label next to the form. **Print** on the label opens the browser's print
  window: choose the label printer and the same paper size. Label sizes: 4 x 6 in portrait (default), 6 x 4 in landscape, 4 x 3 in, 3 x 2 in; 1-20 copies.
- If the task belongs to a **scope**, the form has a *Scope* box (filled in) and the label prints a **SCOPE** line (*number · title*); a task without a scope has neither.
- The *Skid* box prints the same skid again (the barcode does not change) or makes the label of another skid from the same task. A skid belongs to one job.
- The employee who finished a task is now stored with the task (`tasks.completed_by`; tasks finished before have none, the label then shows the person
  who prints it). The barcode is made by `merp/barcode.py` (library `python-barcode`), the label is `merp/labels.py`, the dialog `screens/label_ui.py`.
- **Total at the bottom:** under the part numbers the label prints **TOTAL, the pieces added up, and how many part numbers** (*100 pcs · 12 part numbers*; each line's quantity is the number after the *x*). If a line has no quantity, only the number of
  part numbers is printed (a total of only some of them would mislead). A long list is set in smaller text, by the label itself, until all of it fits above the total (the same on every copy).
- **Labels (Materials):** every label that was made, skid labels (SK...) and the labels of received material (LT...), is in **Materials > Labels**, newest first, with the job and project (or material and supplier), the task or delivery note,
  the contents (*100 pcs · 12 part numbers*, or *12 sheet*), when and by whom. **Scan or type a label number** at the top opens the label: a keyboard-style scanner types the number and presses Enter; typing works the same (*SK000003*, *sk3*, or a plain
  *3* when only one label has that number; the box is emptied for the next scan). An unknown number says so. The list's search box also finds a job, a part number, a task or a supplier. An opened skid shows the total, its part numbers with their pieces, **Open job**,
  and **the label itself**, ready to print again (size and copies); an opened lot shows what was received and what is left, **Open material**, and its label. A skid's label is shown from what was saved with the skid (the part numbers it was printed with); a
  skid label printed before the full codes keeps its short part numbers.
- **Task serial number:** every task has an automatic serial number, **TK000123** (it is the task's own number, never reused, the same everywhere). It is shown next to the task name on the job page, the tree and My work, in the reopen / delete
  dialogs, in Labels and in the audit log. On the label the **TASK** line is the serial number and the task's name is on its own **TASK NAME** line (a label saved before this still shows only the name).
- **A task can make several labels, and each label carries its own parts.** The part numbers box of the label takes the part and its quantity, one per line (*P001-01-24-003 x6*): one label can hold P01-P03 and another P04-P06 of the same task, or the same part split
  over two skids. Every line that names a part of the job (by its full code, or by the short part number inside the task's own scope) and has a quantity is **linked** to that part (table `skid_items`, migration 009; a reprint replaces the links). A line that
  is not linked (no quantity, or not a part of this job) stays printed text and the dialog says so. If the labels of a task carry more of a part than the task counted as made, the dialog warns. Labels made before links existed are read from their text when needed.
- **Void a label (Materials > Labels, administrators):** open the label and press **Void this label**. The dialog lists the parts on it (what the label carries, what would be taken back, the stock now and after) and asks: **take these parts back** (default) or
  keep the parts and void only the label. Taking back writes cancelling rows in `item_movements` (the history stays) for exactly the pieces on that label, never more than the task counted, so the **other labels of the task and their parts are untouched**. A voided
  label stays in the list (the barcode may be on a skid) marked **Voided**; it is not offered for printing again and a second void does nothing. Pieces that a later task already used are not refused: stock may go below zero and the dialog says so.
- **Deleting a task asks too:** if the task counted parts or made labels, **Delete task** asks what happens to them, with *take the parts back* and *void all its labels* chosen by default (each can be changed, and a reason is kept). A task that counted nothing and made no label is
  deleted with the plain question as before. Reopening a task asks the same (see *Reopen task*), and all the choices are written to the audit log (`task.reopen`, `task.delete`, `skid.void`).
- Not built yet: scanning the raw material from this tab into a task, and scanning a skid into a location on the shop layout.

## Overview: the four blocks
The four blocks at the top of the Overview are links: **Not started** opens Jobs & tasks, **In progress** scrolls to *In progress*, **Late tasks**
scrolls to *Needs attention* (not a link while there is nothing in that section) and **Low stock** opens Materials. A page is opened by clicking its own
link in the menu with a small script (`ui.tile_row`, `data-go`), so it is a normal move inside the app, not a reload; the script has no less-than sign in
it, because Streamlit cuts a script there. They can also be reached with the keyboard (Tab, then Enter).

**Open tasks by department** (bottom of the Overview) uses the same colour code as the shop floor plan, one count per colour for each department:
not started and late (red), started but late (orange), not started on schedule (light green), in progress on schedule (dark green), blocked, paused, with the same
legend order. The code lives in one place, `ui.PLAN_STATES` (also sent to the plan), so the two cannot differ. Late = the task's due date has passed;
the bars do not blink. **Every bar uses the full width** (it used to be shorter for a department with fewer tasks): a department with one colour fills the whole bar, with several colours the width is shared in proportion to the number of tasks of each colour. The departments are sorted like the legend: the one with the most serious state first (then the one with more tasks in that state, then more tasks, then the name).

## Find (one search and scan box)
**Find** is at the top of the side menu for everyone, operators included; on a phone it is also a button beside **Menu** at the bottom. One box takes a scanned label or typed text:

| You type or scan | You get |
|---|---|
| Job number, project or customer | The job: status, project, customer, due date, its tasks |
| Part number, description or full code (`P001-01-24-003`) | The part: material, job and scope, needed / made / on the way / available, the tasks that make and use it |
| Task number (`TK000022`, `TK22`) | The task: status, job, department, station, step, who has it, what it makes and uses |
| Skid label (`SK...`) or material label (`LT...`) | What the label says, or the delivery: material, received, left, supplier, PO |
| Material name or short code | Stock, reorder level and the lots with something left |

- A code, an exact number or the only match opens at once; otherwise a short list (8 of each kind) to tap. The box empties after each search, so the next scan does not add to the last one.
- A USB or Bluetooth scanner that types like a keyboard works. On a computer the cursor is in the box when the page opens. The phone camera is not used.
- **It only shows.** The office gets a button to the page where the thing is worked on; operators get none, except **Go to My work** on their own task (or an unclaimed one of their department).
- The rules are in `merp/search.py`, the questions in `merp/queries/search.py`.

## Drawings (the PDF files of a scope)
The drawing files are kept in the database, with their scope.
- **Added by themselves:** every PDF uploaded in **Read drawings** is kept with that scope (even if you close without pressing Apply). **Read the kept drawings again** reads them
  without uploading, for example after changing the cutting rules.
- **The Drawings button** under a scope's title (with the number of files) opens the window: **View**, **Download**, **Delete**, and a box to add more. A task card in **My work**
  and the job, part and task views of **Find** have the same button when the scope has drawings.
- **Viewing:** each sheet is drawn as a picture that fits the window, with **2×**, **4×** and **8×** zoom (drag to move around) and **Previous** / **Next sheet**.
- **Newer files:** a file with the same name replaces the kept one, which stays under **Replaced files**. Deleting the newer one brings the older one back.
- **Who:** everybody signed in may view and download. Only the office (administrator, supervisor) adds and deletes; deleting asks for the word `delete`.
- **Deleting a scope or a job** deletes its drawings; a scope with drawings asks for the word `delete` first.
- **Size:** one file is at most 20 MB. Drawings are part of the backup file. **Setups > Health** shows the space they take and warns from 750 MB of database
  (Neon's free plan holds 1 GB per project). Migration 021.

### How many of each assembly (Read drawings)
An assembly sheet normally says it (`THREE [3] ASSEMBLIES REQUIRED`). When it does not, the number is worked out from the quantities the drawings do give for what goes into it:
the sub-assembly sheets' own numbers, the parts list on the cover and the quantities of the part drawings. The preview says how each number was reached, says so when the
quantities do not agree, and **How many of each** lets you put your own figure before **Apply**. With nothing to go on, 1 is taken and a warning says so.
Reading again into a scope that was built with another number shows **quantity changes from 1 to 3** and Apply corrects the totals.

**A drawing with the totals of all assemblies.** When an assembly drawing has two sheets with its number, the one listing sub-assemblies is what one is made of, and the one
listing only parts is the total of every part (it is used as a check, not as contents). When the drawing only gives totals (10 of SA001 and 10 of SA002), the number of
assemblies is the largest that divides them evenly (10, each taking one of each); change it if that is not right. `A001` is read as an assembly and `SA001` as a sub-assembly
by their letters.

## Station board and Late jobs
Two read-only pages in the **Work** group of the menu. They change nothing: the rules are in `merp/boards.py` (so they can be tested), the pages are `views/station_board.py`
and `views/late_jobs.py`.
- **Station board** (everyone, including operators): pick a **station** (a shape of the shop plan that belongs to a department, Setups > Assignment). It remembers the choice; an
  operator starts at a station of their department. Four tiles (working now, next up with the hours estimated, waiting, late), then cards in four blocks, each in the order
  to work them (started before paused; then the job's priority, due date, job, and the task's place in the job):
  - **Working now**: started or paused, with the live timer and who is on it.
  - **Next up**: not started and nothing to wait for.
  - **Waiting**: waits for an earlier task of the job (named on the card), or someone reported a problem (blocked).
  - **No station chosen yet**: tasks of the station's department (or departments: a station can be in several) that have no station, or whose station is no longer one of the department's
    (the same rule as the shop plan on the Overview). Any station of the department can take them, so they show at each of its stations. They are never counted in the tiles.
  A task with a station belongs to that station only. A card shows the job, task, serial, step letter, due date (red when late), estimate, people, and what the task makes (full codes).
  Long lists show 10 cards at a time with **Show 10 more**. The board is **view only**: **Open** takes the office to the task on its job page, and an operator to My work (only for a task
  that is theirs, or nobody's yet in their department, because My work shows nothing else). It needs a signed-in browser, like every page: for a screen on the wall, sign in once and
  leave it open (it refreshes by itself). There is no link that works without signing in, so job data is never on an open address.
- **Late jobs** (administrators and supervisors): tiles (late jobs, at risk, late tasks, blocked), **late tasks by department**, then three lists you tap to open the job.
  - **Late**: the job's due date has passed, or an open task's has. *How late* is the larger of the two; the list starts with the most days late. *Held up in* counts the late tasks by
    department and station ("Laser · LASER 1 (2), Welding (1)"). *Done* is the share of the estimated hours worked (a finished task counts all of its estimate, a running task what it has run,
    never more than its estimate); a job whose tasks have no estimate uses the share of tasks finished.
  - **At risk**: not late yet, but due within 7 days (`boards.AT_RISK_DAYS`) with less than half (`boards.AT_RISK_DONE`) of the estimated hours done. A job with no due date is never at risk.
    There is no "waits for a late task" rule: a task waits only for tasks of its own job, so that job is already in the late list.
  - **Blocked**: tasks someone reported as a problem, with department and station.
  Finished and cancelled jobs are never shown. The hours rule does not know shifts or days off, only the estimates; a rule that checks the hours left against the people available can be added.

## Assignment (department, stations, steps)
**Employees and departments:** in **Setups > Employees** (and on the Accounts page) a person can be put in **several departments**. **People belong to a whole department, not to a station or a step:** anybody who works in a department can do any station and any step of it, so Setups > Assignment only says which stations a department has and which steps are done at each one. The people lists (task assignment, My work's department queue, the Departments page) use all the departments of a person. Table `employee_departments` (migration 015: everybody keeps the department they had; `employees.department_id` is no longer used). **Who a task can be given to:** the people of the task's department (Add task and the *Assign operators* list on the job page). *Show everyone* lists every employee, and people already on a task stay in its list so saving does not drop them. My work's department queue is not narrowed: anybody of the department can claim a task. (Migration 016 removed the short-lived table that chose people per step.)

**Setups > Assignment** connects three things in one place: a **department** has **stations**, and a station is where some **steps** are done. The stations are the shapes drawn in **Setups > Stations** (the plan, formerly *Shop layout*), which no longer has a department box: the department of a station is chosen here.
- **Add a station:** open a department's card, choose one or several shapes under **Add stations** (it offers every shape that is not a station of this department yet) and press **Add**. **A station can be under several departments:** a bench that does fitting and welding is added to both. It is listed under each, named *WELDING / FITTING 2 · also in Fitting*, and under each department you choose only the steps of that department done there (saving one department leaves the other's steps alone). **Remove a station** (under the steps; it asks first) takes the station and the steps of *this* department off it; if it is a station of another department too, it stays there with its steps. The shape stays in the plan and the steps keep their department.
- **Steps of a station:** the card lists its stations; choose the steps of each station (shown as *J - Water jet*) and press **Save** (one save per department, all or none per station).
- A step can be at several stations, but only of **one department**: a step that is already done at a station as a step of another department is not offered, and the server refuses it. A step may change its department between the departments of its bench.
- A step put at a station becomes a step of that station's department (the department the task generator puts its tasks in). **Setups > Steps** still has the Department box; it is refused while the step sits at a station that does not belong to the new department (change it in Assignment).
- Taking a step off all its stations keeps its department. A station whose shape is deleted from the plan is ignored (its rows stay but do not count).
- A line at the top lists steps that have no department yet; each card lists the steps of its department that are at no station yet.
- Tables `station_departments` (migration 014: it also copies the departments that shapes already had in the old editor, then removes `dept` from the saved shapes) and `station_steps` (migration 013, which also makes every reference to a step letter follow a changed letter: `ON UPDATE CASCADE`). The audit log records `station.add`, `station.remove`, `station.steps` and `step.letter`.

## Stations (the shop plan)
**Setups > Stations** (formerly *Shop layout*; administrators only; it is a setup of the shop, not a page for daily use, so it is not in the Work menu) is a diagram editor for the plan of the fabrication shop.
- **Starting point:** the old drawing MMF-SSL rev. A (2025-07-31, scale 1/16" = 1'-0"), without its sheet frame, ruler, title block, revisions table and compass.
  The 44 machines and storage areas of the drawing are shapes (rectangles, the two TEMPORARY STORAGE areas are L-shaped) with their names; the walls, doors,
  bay letters, the BAY DOOR and RECESSED PIT labels stay as the fixed background drawing (not editable yet).
  **Only the building is kept:** the parking lot, paving, road, the offices block (and the names of its rooms) and all writing outside the walls are
  removed. What counts as the building is the list `BUILDING` (two rectangles) in `tools/build_shop_layout.py`.
- **The text fills its shape:** the name is drawn as large as fits the box (wrapped at the words, never cut), whatever the size of the box; resize a shape and the text grows or shrinks with it. It is worked out in the browser from the box, so it is not stored. The result depends a little on the font of the computer (the drawing's font is Century Gothic, and another one is used where it is missing), so a long name can sit close to the edge.
- The panel of the selected shape (editor) and the task list (Overview) sit **beside** the plan on a wide screen, under it on a phone, so they never cover a shape. In the editor the column is always there (it says *Select a shape ...* until you pick one), so the plan does not change width.
- **Administrators** can drag a shape to move it, drag one of its 8 dots to resize it, rename it (the panel on the right, or two quick taps on it),
  type its width / height / position in feet, turn its text 90 degrees, add a rectangle, duplicate, delete, undo and revert. **Save** keeps the plan for
  everybody (nothing is saved while you drag, so nothing reloads the page); the status next to it says *Unsaved changes* / *Saved*.
  *Back to the original drawing* (under the plan) throws the saved plan away.
- **Department of a shape:** not chosen in the plan. A department gets its stations in **Setups > Assignment** (table `station_departments`, keyed by the shape id, so it
  stays when the shape is moved, resized or renamed). A department can have several shapes, and a shape can be in several departments (migration 018: the key of `station_departments` is the pair shape + department). The Overview map lights a shape for the open tasks of any of its departments, and the *Stations linked to a department* list shows one row per department.
- **Station of a task:** when a department has several shapes in the plan (for example four welding stations), the **Add task** and **Edit task** forms show a
  **Station** drop-down under *Department* (it only appears when the department has shapes; it follows the department without reloading the page). The choices are
  the names of the shapes linked to the department, so give each station its own name in the editor (*WELDING FITTING 1* to *4*). *Any station* (the default) keeps
  the old behaviour: the task lights every shape of the department. With a station chosen (`tasks.station_id` = the shape id), only that shape lights up for the task and
  its panel line ends with the station name. If the shape is deleted or the department changed, the task counts for the whole department again.
  **Names are in capitals:** the editor draws every name in capitals and now also stores it that way (it turns what you type into capitals), and the Station list shows the name the plan draws, so a shape typed
  as *fITTING* is *FITTING* in both places (an older name stored in lower case is shown in capitals too, and becomes capitals in the database the next time the plan is saved). Two shapes of a department with the same name
  are listed with where they are (*FITTING (8.9 ft from left, 8.9 ft from top)*: the numbers the editor shows when you select the shape). **Setups > Stations** has a list under the plan, *Stations linked to a department*,
  with every shape that has a department: its name, department, place and size, to find one in the plan or to spot a shape with a wrong name or department.
- **Phone:** the Setups tabs (Materials, Departments, Stations, Steps, Employees, Assignment) are wide, taller buttons with an icon, in two columns that fill the screen width (CSS only, `.st-key-setups_area`); on a computer they stay in one row.
- **On the Overview** (under the four blocks, *Shop floor*) the same plan is shown read only (`shop_layout_ui.overview_plan`, the editor component in
  `mode="view"`). Every shape with a department is coloured by that department's open tasks (jobs that are cancelled or tasks that are done do not count):
  **Not started and late** (red, **blinking**: nobody has started the task and its due date has passed) over **Started but late** (orange, **blinking**: in
  progress, paused or blocked and past its due date) over **In progress, on schedule** (dark green) over **Blocked** (soft red) over **Paused** (purple) over
  **Not started, on schedule** (light green; a task with no due date counts as on schedule); a department with no open task stays white. "Late" uses the due date
  of the task, as the *Late tasks* block does. With *reduce motion* set in the computer nothing blinks (the strong colour stays). The legend above the plan
  names the colours, most serious first (not started and late, started but late, not started on schedule, in progress on schedule, blocked, paused). The frame of the plan is as tall as the plan is at that width (no empty space above and below, also on a phone).
  So all the shapes of a department light up together (the tasks do not say on which machine they run). The view is **fixed**: no zoom, no moving, no Fit button (it always shows the whole plan; on a phone a touch on it scrolls the page as usual). Tap a shape to see the department and its tasks
  (the department name on top, then for each task: job number, task, status, the people assigned, and the due date in red when it is late; the first 12 tasks). The Overview refreshes by itself when anybody changes a task.
- Zoom and move: drag the background, scroll or pinch, the Fit button or a double-click on the background. A view of the saved plan for everybody comes
  later, with the material locations.
- The feet are calculated from the drawing's scale (1/16" = 1 ft) and are **not checked against the real building yet**.
- Stored in the table `shop_layout` (one row: the shapes as JSON; no row = the original shapes). The drawing is `assets/shop_layout_bg.svg`, the original
  shapes `assets/shop_layout_shapes.json`, both made from `assets/source/shop_station_layout_rev_A.pdf` by `python tools/build_shop_layout.py`
  (needs `pdftocairo`; the PDF has no text, so the labels are typed in that script). The editor is `components/shop_editor/index.html`
  (plain HTML and JavaScript, no build step), wrapped by `screens/shop_editor.py`.
- To come: the real machines and outer dimensions, rooms and the other texts as editable objects, and the stored material on the plan.

## Jobs & tasks: Cards and Tree
**Jobs & tasks** has two views (the switch at the top; it was called *Blocks* before): **Cards** (the default) starts with the **job cards**; tap a job card and the job opens with its **task cards** under it
(grouped by scope when the job has scopes). **Tree** shows every job as a bar that opens into its scopes and tasks; tapping a task there opens its job in the Cards view.

## Parts, sub-assemblies and assemblies (the four levels)
The shop works with four levels: **raw material, parts, sub-assemblies, assemblies**. A **job** is the umbrella, a **scope** is a sub-job, and every scope has its own list of items.
- **The assembly tree:** **Jobs & tasks > open a job > the scope's *Parts and assemblies*** shows the scope as a tree: the **assemblies** at the top (with how many the scope needs), under each the
  **sub-assemblies and parts that go into it**, indented, and under a sub-assembly its parts. The quantity on an indented line is how many go into **ONE** of the line above (*In one*); the **Needed** column is the total,
  **calculated** from the tree: *6 × A001 > 2 × SA001 > 3 × P001* needs 6, 12 and 36. Change the 6 once and everything below follows. An item that goes into several places (a sub-assembly in two assemblies, a part in
  both a sub-assembly and straight into an assembly) is listed under each and its total is the sum. The progress columns (Planned, Made, Available) show on the first line of an item.
- **When the page opens:** the list is **closed** for a scope that already has items (press it to open); for a **new scope with nothing in it** it is open, with an **Add assembly** button. The job number (navy block) and the scope number (navy outline)
  in the headings use the navy of the logo so they are easy to find.
- **Building it in the tree:** open the list and press **Edit tree**. The tree then has controls on every line, so a scope is built from the top down:
  - **Add assembly** (under the list) opens a small form *inside the tree*: part number, description (optional), how many the scope needs. Each **Add** is saved at once and the form stays open for the next one; **Close** hides it.
  - **+** on an assembly adds a **sub-assembly or a part inside it** (the form shows *Sub-assembly / Part*); **+** on a sub-assembly adds a **part inside it**. The quantity you type is how many go into **ONE** of the item above.
  - The **In one** and **Needed** boxes on each line are editable: change *In one* (how many go into one of the item above) or, on a top line, *Needed* (how many the scope needs); the totals below are recalculated and the message lists
    what changed. An item that is inside another shows its calculated total (it cannot be typed on its own).
  - The **⋮** menu of a line: **Edit** (level, part number, description, *Made of*), **Take out of A001** (asks first; the item stays in the scope, and if it goes nowhere else it is at the top again with the quantity it had; it is still in
    its other parents) and **Delete** (refused while the item is in a recipe or a task, or when pieces of it have been counted, and the message says which and what to do; what was inside it stays at the top).
  - **Deleting several items together:** every line has a tick box at its left. **Tick all** and **Untick all** are above the tree, and **Delete ticked (n)** next to them asks first, naming what will go. It is all or none: if one ticked item is stuck (it is in the recipe of an item that is not ticked, it is on a task, or pieces of it have been counted) nothing is deleted and each stuck item is named with its reason. Tick an assembly together with what is inside it and both go; what is inside a deleted item and is not ticked stays at the top with the quantity it had. Each deleted item is one line in the audit log.
  - **Deleting items that have history (administrators only):** pieces counted on an item (made, used, scrapped) and tasks that make or use it normally stop a delete, and the message says which. For an administrator that message is a question instead: *Delete N items and erase their history?* It says how much goes (counted entries, lines of tasks that make or use the items, links of printed labels) and offers **Yes, erase the history and delete**. The counted pieces then disappear from the made-parts lists, nothing is put back into stock, the tasks and the printed labels themselves stay, and it cannot be undone; the audit log records what was erased. Supervisors are told to ask an administrator. A recipe of an item that is not being deleted still stops it for everybody: tick that item too. The same question comes from a line's own **Delete**. The rule is checked on the server, not only on the screen.
  - Under the tree a line adds it all up: **This scope needs in total: N pieces of parts (K part numbers) · sub-assemblies · assemblies** (the *Needed* quantities, so a part that goes into several places is counted in all of them).
    Press **Done editing** (top or bottom of the list) to go back to the table with the progress columns (Planned, Made, Available). Step letters are not in this editor: they are in **Edit steps**.
- **The buttons are on top and at the bottom:** **Edit tree**, **Edit steps** and **Paste a list** are at the top of the opened list as well as under it, so a long list needs no scrolling (in the tree editor the top row is **Done editing** and **Paste a list**; in the steps editor it is **Save changes** and **Discard changes**).
- **Pasting a list:** **Paste a list** (next to *Edit tree*) opens the older dialog for many items at once (each Add is saved at once; **Done** closes it).
  - **Step by step:** choose **Add under** (*Top of the tree*, or an assembly, or a sub-assembly), what you are adding, optionally pick **items already in the scope** (with how many go into one of the parent), and type new ones one per line:
    *part number, quantity, description* (description optional; commas, semicolons or tabs, so a list from Excel can be pasted).
  - **Paste a tree:** one box for the whole tree, each line indented under what it goes into (a tab or spaces; `-` bullets are fine): *A001, 6, Frame* / *  SA001, 2, Weldment* / *    P001, 3, Base plate*. Top lines are assemblies, one step in
    sub-assemblies, two steps in parts; end a line with `, part`, `, sub-assembly` or `, assembly` to say otherwise (a loose part straight under an assembly: `P009, 4, Loose bracket, part`). Pasting the same tree again changes nothing.
- **Rules (both ways of adding):** a part number the scope already has is **linked, not created again** (it keeps its level); the message says which quantities were recalculated. A bad line is reported with its line number and nothing is added.
  A part number is unique within its scope (not case-sensitive). Quantities are whole pieces, 1 to 1,000,000, and no total may pass 1,000,000. A part goes into a sub-assembly or an assembly, a sub-assembly into an assembly, nothing goes into
  a part. An item that already goes into another one cannot also be put at the top (its quantity is calculated); an item taken out of the tree keeps the quantity it had and is at the top again. Quantities typed earlier (before the tree) for
  items you now put under another are replaced by the calculated ones; the message lists them.
- **Changing an item later:** in the tree, the **⋮** menu of its line, then *Edit*: level, part number, description, and **Made of** (what goes into one of it, with the quantities, which is also how you take something out). An item that goes into another shows its
  *Needed* as calculated and says where it goes. *Delete* is refused while the item is in a recipe or a task (the message says where); deleting an assembly leaves what was in it at the top of the tree.
- **What a task makes and uses:** Add task / Edit task show **What this task makes and uses** as soon as the task is in a scope that has items. *This task makes* = items with the quantity for the whole task (raw material into
  parts: just the parts; parts into sub-assemblies; sub-assemblies into assemblies). *This task uses* = items of a lower level than what it makes. When the outputs have recipes the page says what they take and
  **Fill 'uses' from the recipes** puts those in (change them if the shop does it differently; the page only warns). The quantity of a made item starts from what the scope's other tasks do not already make.
  The same item cannot be both used and made by one task; a task outside a scope has no items. **Raw material stays under Materials** (and the lots, scanned at the task).
- The table shows **Planned** per item: *10 of 10* (green) when the tasks make exactly what is needed, *6 of 10 (4 missing)* / *12 of 10 (2 extra)* / *No task makes it yet* (orange), so a part nobody makes is easy to see.
  The task cards (job page and My work) show **Uses** and **Makes**. The skid label's part numbers start from what the task makes with their full codes (*P001-01-24-003 x10*), and can be changed.
- Deleting a scope deletes its list and recipes; its tasks stay and lose their makes/uses lines. Moving a task to another scope empties its makes/uses lines. Tables `scope_items`, `item_components`, `task_items`
  (migration `006`; the tree is `item_components`, no new tables); the rules are in `merp/items.py` (`items.violations()` lists rows that break them, including a total that does not match the tree), the screens in `merp/items_ui.py`.
- **Counting while the work is done (progress):** a task that is running or paused has a **Count pieces** button (on the job page and in My work). For each part the task *makes* there are **Made** and **Scrap**
  buttons with a quantity box; for each part it *uses* there is **Used**; **Undo** takes back the latest count of that part (made, scrapped or used). Every press is saved at once and is a row in the
  `item_movements` ledger (who, when, which task): nothing is edited or deleted, a correction is a new row with the opposite quantity, the same way the stock ledger works. Scrap is not counted as made.
  The list shows **Made** (*6 of 10 · 1 scrapped*) and **Available** (made minus used, over all tasks of the scope), and the task lines show the progress (*P001 6 of 10 (scrap 1)*). The history of an item is under
  *Edit* on it (*Counts so far*).
  - **Finishing a task:** the Finish box has a **Pieces** part with one box per part the task makes or uses. It starts from what was counted (from the plan when nothing was counted) and only the **difference** is written,
    so nothing is counted twice. Making less or more than planned is accepted (the list shows *missing* / *extra*). If a task used more pieces than were made, the finish still goes through and warns who to tell.
  - **Rules:** counts need a started task (a finished one must be reopened by an admin first); a part can only be counted in the role it has on the task; the quantity is a whole number from 1 to 1,000,000; using more than
    was made is allowed and warned about (not refused, as with stock); a part that has been counted can no longer be deleted, change level, be taken off its task or move with the task to another scope; counts of a deleted task
    stay (the pieces exist), counts of a deleted job, scope or item go with it. The counts are in `merp/items.py` (`record`, `undo_last`, `finish_counts`), migration `007`; `items.violations()` also checks the counts (no negative totals, same scope, right role, a taking back mirrors its count).
  - The skid label's part numbers use the quantities really made (the plan for a part nobody counted), each as its full code.
- Not built yet: using the made parts as scanned inputs to the next task, and offcuts.

### The full code and the made parts in Materials
- **Full code:** part numbers repeat from scope to scope and from job to job (every scope has its P001), so a piece is named by its **full code: part number - scope number - job number**, for example **P001-01-24-003** (part P001 of scope 01 of
  job 24-003). It is worked out when it is shown (never stored), so it follows a renumbered scope or job. It is on the skid label's part numbers, in the task lines of **My work** (*Makes* / *Uses*), and in Materials. The job page, where
  the job and scope are already in the heading, keeps the short part numbers.
- **Materials > Parts / Sub-assemblies / Assemblies:** every piece a task has counted (the Count pieces buttons, or the Pieces boxes of Finish task) is in stock here, as soon as it is counted. Each row is one item of one scope of one job:
  its **code**, job (with project), scope, **In stock** (made minus what later tasks used), **Made** (against what the scope needs), **Used** and a status (*In stock*, *None left*, *Used more than made*). Scrap is counted but is not stock.
  The search box finds a code, a job or a scope. *Also list the ones that are not made yet* adds the items nothing has counted.
  Tap a row for the numbers, **Open job**, the **History** of every count (who, when, which task, taken-back counts) and **Made and used by** (the tasks that make or use it, and what it is made of).
- **Job and Scope boxes (Parts, Sub-assemblies, Assemblies tabs):** above the list, **Job** and **Scope** narrow those lists to one job, and to one scope of it (the Scope box lists only the scopes of the chosen job; with *All jobs* it lists every scope with its job number). The choice stays when you move between Made parts, sub-assemblies and assemblies and when you open an item and go back; changing the job resets the scope to *All scopes*. A choice that matches nothing says so and says how to see the rest.
- **Raw material** (the first tab) is the list of stocked materials as before (raw material, and anything kept as a stocked material; its Level column says which). It has no second row of buttons: the tabs above are the kinds (Raw material, Parts, Sub-assemblies, Assemblies, Labels). The Parts, Sub-assemblies and Assemblies tabs read the counts that already exist: no new table, no migration.

## Jobs and scopes (a level between job and task)
On a job page the tasks of each scope are folded away under **Tasks (n)**, like the parts list: press it to open them. Arriving at one task from the Tree view opens its group.
A **job has no title of its own**: it is its **job number** (typed by the office, unique) and its **project** (a project belongs to one customer). A scope has a **number and a title**. Migration `005` (once, at the first start after this update) deletes the old job titles and numbers the scopes that already exist 1, 2, 3 ... per job, in the order they were made. **Back up the database before that first start**: the titles are gone for good.

A big job can have **scopes** (parts of the job); every scope has its tasks. Job > scope > task. Scopes are optional: a job without scopes is the flat task list as before, and
existing jobs and tasks are untouched (`scopes` table, `tasks.scope_id`, both added idempotently at start).
- **Jobs & tasks > open a job > Add scope** (scope number, scope title, description). The number is typed by the office and is unique within its job (not case-sensitive: *a* and *A* are the same, *01* and *1* are not). The task list then shows one heading per scope (*Scope 01 · Base frame · x of y tasks done*) with its tasks under it; tasks with no scope are
  listed last under *No scope*. The **...** button of a scope has *Add task here*, *Edit scope* and *Delete scope* (the tasks are kept and fall back to *No scope*).
- **Add task / Edit task** show a **Scope** drop-down (only when the job has scopes); *No scope* keeps the task directly under the job. Edit task can move a task to another scope.
- The **Tree** view has the scope as a node of the tree: Job > scope (click it to open; *x of y tasks done*) > its tasks (still nested under the task they wait for). Tasks without a scope are under *No scope*. A job without scopes shows its tasks directly. Task numbers (1., 2., ...) still count per job. Deleting a job deletes its scopes with it.
- A scope is always written **Scope number · title** (for example *Scope 01 · Base frame*), so it is never mistaken for something else. The coloured line beside each task (Tree and Cards) uses the **same colour code as the Overview plan** (`ui.PLAN_STATES`, `ui.task_state`): red not started and late, orange started but late, light green not started on schedule, dark green in progress on schedule, soft red blocked, purple paused; done tasks stay blue.
- **Prerequisites (what a task waits for):** in Add task and Edit task, **Prerequisites** lists the other tasks of the job; a task cannot be started or finished until every task chosen is completed. Edit task offers **every other task of the
  job**, also one added after this one (a task you remember later can be made the first step: create it, then edit the earlier task and pick it). The number in front of a name is only the order of creation and is not a rule.
  A task that already waits for this one (directly or through others) is not offered, and a choice that would make a loop (A waits for B, B waits for A) is refused with a message; the job is locked while this is checked, so two people
  cannot each add half of a loop at the same moment. Tasks of other jobs and the task itself are never accepted. The code is `services._set_prerequisites` and `services.possible_prerequisites`.
- **No task numbers** are shown any more (Tree and Cards); they were only the order of creation in the job (the number is still stored and shown in the prerequisites lists).
- **Order inside a scope** (and under *No scope*): most urgent first, in the legend order of the plan (red not started and late, orange, light green, dark green, then blocked and paused), **done tasks last**; the same colour order as the side lines. In the Tree, tasks that wait for another stay nested under it and each level is sorted that way. The **scope bar** gets the colour of its most urgent open task (a red task makes the scope red; all done: blue) (`ui.urgency`, `ui.scope_colour`).
- The job bars of the Tree view are taller (about 4 rem, `.st-key-treejob-*`), so they are easy to tap on a phone and a long project name has room; the job number and project are large and extra bold (1.3 rem, weight 800).
- The Tree shows the **scope description** beside the scope name (on a phone it wraps under it); no description, nothing extra.
- **Tree tasks are clickable:** a tap (or Enter) on a task of the Tree opens its job in the normal task list (the task cards) and scrolls to that task, which is outlined for a moment. Each task has a hidden button (`st-key-tt-<id>`, `display:none`) that one small script presses, so it is a normal move inside the app and not a page reload; the job is opened from the button's callback (`open_task`), so it runs the script once. *All jobs* goes back to the list as you left it (Tree or Cards).
- **Phone, bottom of the screen:** a **Menu** button on the lowest row with **Find** beside it, next to Streamlit's own *Manage app* button on the right and as high as it (2.6 rem). Menu opens the side menu with every page; the row of tabs (Overview, Jobs & tasks, My work, Notifications) is gone. A person who does not see *Manage app* sees the buttons at the left with the rest of the row empty. Computers show no bottom bar (`ui.bottom_nav`).
- On a phone the job's four buttons (*Add scope*, *Add task*, *Edit job*, *More*) are in **two columns** (two rows of two); on a computer they stay in one row (`.st-key-jobactions`).
- The Overview and the reports still work per task and per job as before; My work and the barcode label know what a task makes and uses (see *Parts, sub-assemblies and assemblies*).

## Reports (admin and supervisor)
**Reference > Reports** has one tab per report. For now there is one:
- **Man-hours per job:** every job (also finished and cancelled ones, the time was spent) with its number, project, status, number of tasks,
  **man-hours**, **clock hours** and the estimated hours of its tasks; the job with the most man-hours is on top.
  Tapping a job shows its man-hours by department and task by task (department, status, people, clock hours, man-hours).
- **Two dial gauges** on top (all jobs; for one job when you open it) show the man-hours and the clock hours against the **expected hours**, which are the
  estimated hours given to its tasks. The dial is green to orange to red and runs from 0 to 150% of the expected hours; the tick is 100%. Within the
  expected hours the needle is in the green, close to them in the orange, over them in the red (the needle stops at the end of the dial). With no expected
  hours the dial is grey. The dial is an image made in `ui.gauge_row` (`st.html` removes inline SVG).
- **How it is counted:** *clock hours* are the time on the task clocks (`worked_seconds`, plus the run in progress, so a running task is counted up to
  the moment the page was drawn). *Man-hours* add up the time **each person was on the task's clock** (see Time tracking below). Time counted before
  people clocked themselves is kept as it was (clock hours x the people assigned) in `tasks.legacy_seconds`. Opening a job shows **who worked on it**, per person.
- **Material consumption** (second tab): for every material used in a **finished** task, the **expected** quantity (what was planned on the tasks), the
  quantity **used** (what was written down when the task was finished, material an operator added by hand included), the difference and a bar that is full
  at 150% of the expected quantity (tick = 100%; green within, orange above 80%, red over). Two tiles count the materials used and those over expected.
  Tapping a material shows a dial for it and the finished tasks behind it, task by task. Quantities are per material in its own unit, so there is no
  total over all materials. Tasks that are not finished yet are left out, because their used quantity does not exist yet.
- **Excel and CSV** buttons under the job list, the job's tasks and the material table (`merp/export.py`). Text that starts with `=`, `+`, `-`, `@` is written
  as text so a spreadsheet never runs it as a formula; times are Toronto time; the CSV has a byte-order mark so Excel shows accents correctly.
- Code: `views/reports.py`; it only reads, nothing is changed by looking at it.

## Time tracking (each person clocks themselves)
A task is running exactly while at least one person is **on its clock** (`time_entries`: task, person, start, end). In **My work** a person taps **Start/Resume**,
**Join** a task that is already running (only people assigned to it), **Stop my time** (others stay on it) or **Pause** (when alone). A person is on **one task at a
time**: starting another takes them off the first, and the app says so (the first task pauses if nobody is left). **Jobs & tasks > Start** (supervisor) puts everybody
assigned on the clock, or one unnamed person when nobody is assigned. Finishing, reporting a problem, resetting or cancelling takes everybody off. Switching off or deleting
an account takes the person off the clock; their hours stay (as *Not named* after a delete). A person left on the clock for 12 hours raises a notification.

## Notifications (administrators and supervisors, in the app only)
**Work > Notifications** (the menu shows how many are not read): a task reported as blocked, a task that became late, stock that ran low or went below zero, a person left
on a clock for over 12 hours. Written when the event happens (blocked, stock) or by a check that runs at most once a minute while an office page is open (late, long run).
Each event is told once (`dedupe_key`); read marks are per person; the last 30 days are shown. Code: `merp/notifications.py`, `views/notifications.py`.

### Read drawings (the tree, materials, quantities and steps from the assembly and part drawings)
**Read drawings** is right under the scope's title (blue on a scope with nothing in it), beside **Generate tasks**. Add the assembly drawings, the part drawings, or both at once (any number of PDFs; the app tells which sheet is which).
- **Assembly drawings:** the bill of materials of each sheet says what an assembly or sub-assembly is made of and how many go into **one** of it. The notes (*THREE [3] ASSEMBLIES REQUIRED*) say how many of each top assembly the scope needs. The app builds the tree from that: assemblies at the top, sub-assemblies and parts under them, the totals calculated. A cover page (a list of every part with its total) is used as a check.
- **Checks, shown before anything is saved:** the totals the tree calculates are compared with the cover list and with the *required* numbers in the notes; a mismatch, a sub-assembly with no sheet of its own, or a wrong level is said in a warning. The hardware on the drawings (screws, nuts) is listed, but not made into items or tasks.
- **Part drawings:** the title block of each sheet gives the material, thickness, finish, quantity and bends (see below). Where there are no part drawings, the material and thickness come from the bill of materials.
- **Matching with Setups > Materials:** the material on the drawing has to be the **substrate** of a material in Setups (same words in any order; a shorter substrate such as *Stainless steel* also fits *316 Stainless Steel*, and the one that says the most wins) and the size on the drawing has to be that material's **thickness** (typed in inches or millimeters, the unit is converted). The **length and width** of a sheet are never compared, so every sheet size of the same substrate and thickness matches. The cutting step is the one chosen on that material's page (Setups > Materials). Rules typed with a material name and thickness (older way) still work when no material matches. The preview has a **Material in Setups** column with the sheets it found, and a part that finds no rule says why: no material has that substrate and thickness, or the material found has no cutting rule yet.
- **Preview:** the tree (level, quantity in one parent, quantity needed in all, route, *Will be added* or *Already in this scope*), then the parts (material, thickness, bends, the material in Setups, route). A material that is neither in Setups nor in a rule is marked *new*.
- **Apply:** one press builds the tree (all or none), puts the material and thickness on the parts, gives each part its route (the cutting step of the material's rule, then the Rolling step or the Press brake step for bends) and gives the assemblies and sub-assemblies the route of the Assembly (fitting) step. An item that already has a route keeps it. The list stays open afterwards, ready for **Generate tasks**. Applying twice changes nothing.
- **Parts in no assembly** (for example parts only on the cover list) are added as loose parts only when a tick box asks for it.
- A scope that already has items is merged: a part number already there is linked, not added twice; an item that is a part in the scope but an assembly on the drawing stops the whole apply with a message.

### Read drawings, part sheets only (material and thickness from the part drawings)
Press **Read drawings** under the scope's title and add the part drawings (PDF). The app reads the title block of every sheet: the drawing number is the part number, and it takes the material, thickness, finish and quantity. A preview shows what it will do for each part (*Will be set*, *Already set*, *Not in this scope*, and a note when the quantity on the drawing differs from what the scope needs); **Apply** puts the material and thickness on the parts. Nothing is saved before Apply, and applying twice changes nothing. The spelling of a material or thickness that already exists in the lists (for example a cutting rule) is kept. A tick box also adds the parts the drawings have and the scope does not, with the quantity of the drawing. A warning shows when the drawings are of another job. Sheets without a title block (cover, assembly sheets) are skipped, and a scanned PDF (a picture) has no text to read. It also reads the bend callouts of each sheet (for example *UP 90° R 1/8"*) and, with the box **Also set the route from the bends** ticked (the default), gives a part that has no route one: the cutting step of the cutting rule that fits its material and thickness, then **C** (rolling) when a bend has a large inside radius (R 1" or more and at least 10 times the thickness, as on a half cylinder with R 14 7/8"), then **K** (press brake) for a tight radius (R 1/8", R 5/64"). A flat part gets only its cutting step from the rule (so its **Steps** column shows it, for example J or L). A part that already has a route keeps it, and one with pieces counted through its steps is left as it is. Nothing else (finishing, painting) is added; add it in Edit steps. The tasks the generator makes afterwards wait for the cutting task that already exists. Other steps still come from the routes you set and the cutting rules. The reader is `merp/drawings.py` and uses the `pypdf` package. No migration.

### Setup health (Setups > Health)
An administrator opens **Setups > Health** to see, in plain words, what in the setup stops the app from doing its work by itself. Nothing is saved there and the list is made again each time. Each issue has a colour (**Blocks work**: the app cannot do something until it is fixed; **Check**: it works but gives a worse result, or a number looks wrong; **Good to know**), says why it matters, names what it is about (up to eight, then "and N more"), says what to do, and has an **Open** button that goes to the Setups section where it is fixed. When nothing is wrong it says so. The checks (`merp/health.py`, no migration): steps with no department; no step marked Rolling, Press brake or Assembly, or its step switched off; cutting rules that point at a switched-off step; materials with a substrate or a thickness but not both, materials with no cutting rule, and materials with the same substrate and thickness but a different cutting step; cutting rules that are in no material; stock that does not match its history; departments that have steps but nobody in them; shop-floor people with no department; stations with no step and steps done at none of the stations of their department; open tasks that could have a station or an operator but have none, and no backup in the last 30 days. A check that fails shows up as one issue of its own and does not hide the others.

### Generate tasks (the departments' tasks from a scope's list)
Press **Generate tasks**, right under the scope's title (blue while the scope has parts and no tasks; greyed out while it has no parts). It shows a preview table, and **Create** makes the tasks (nothing is made before; all of them or none). Migration 011.
- **Fill in the details first:** in the table, before pressing Create (nothing is sent or redrawn while you fill it in; **Create** reads it all at once), you can change each task's **name**, **station**, **operators**, **hours**, **start** and **due** date and **instructions** (tap a cell, type or pick). The department, what it makes and uses, what it waits for and its step come from the scope and are not typed. A wrong entry (no name, due before start, a station of another department) says which task and creates nothing.
- **Steps:** two more steps, **C** rolling and **K** press brake. Every assembly process (welding is W, but gluing, drilling, riveting and fitting) goes under **N**, fitting. **What a step is for (migration 019):** the app does not look for the letters C, K and N. The step page in **Setups > Steps** has **Used for**: *Rolling* (parts with a large bend), *Press brake* (parts with a tight bend) and *Assembly (fitting)* (assemblies and sub-assemblies with no route). Read drawings and Generate tasks use the step that has each role, whatever its letter, so a step can be renamed to RL, PB or FT and everything follows. Only one step has each role; choosing it on another step takes it off the first. If a role has no step, or its step is switched off, the preview says so in the Route column instead of leaving it blank, and the generator lists the assemblies it left out. The migration gave the roles to existing steps by their names (rolling, brake or bend, fitting or assembly) and then by the old letters. **Setups > Steps** has a **Department** for every step: the generated tasks go to it (a step with no department blocks the creation and the preview says which).
- **Material and thickness:** every item has a **Material** box and a **Thickness** box (Edit part or assembly, or tick items in *Edit steps* and press *Set material*, which is saved at once). Both are choose-or-type boxes: a new material or thickness typed in one place (a part or a rule) is offered in the other boxes from then on. It is a note, not stock: nothing is taken from raw material. Migration 012.
- **Cutting rule** (**inside a material**, Setups > Materials: open a material and use *Cutting rule* under its details): define the material first, then choose its **cutting step** (shown as *J - Water jet*) and press *Save rule*. There is no thickness box, because the thickness is already part of the material. A material has one rule; saving again replaces its step, and *Remove the rule* deletes it. The rule belongs to the material with the same name as the material written on the part (capitals and spaces do not matter); renaming the material renames its rule. A part with no steps of its own starts at the step of the rule of its material, whatever the thickness written on the part. Rules made earlier with a thickness (a material and a thickness, 3/4, 3/4" and 3/4 in being the same) still work: they are listed under the material as *Older rules of this material with a thickness* and win for that thickness. Rules that are in no material (on a thickness alone, or with a material nobody defined) are listed under *Cutting rules that are in no material yet* on the Materials list, where they can be deleted; add a material with the same name and they move inside it. The materials you define are also offered as the material of a part. A part with no steps and no matching rule is left out and listed in the preview. A sub-assembly or assembly with no steps goes through **N**. Rules made before the two boxes keep working with the words they were made with.
- **One task per step and material:** parts that go through the same steps up to this one and have the same material and thickness share a task (one nesting run for a material). Each task makes its items in the quantity the scope needs, in the department of its step, with no person (operators claim it as usual).
- **Order and recipes:** a task waits for the task of the step before it. The first task of an item uses what the recipe asks for (pieces go in once, not at every step) and waits for the tasks that make them.
- **Again and later:** an item and step that a task of the scope already makes is not made a second time, so generating again after adding parts makes only the new tasks. If the scope changed since the preview, nothing is made and you are asked to open it again.
- **Station and operator of each task:** a generated task is put at the station that does its step (Setups > Assignment) and given to a person of its department (Setups > Employees: active shop-floor people who work in it). With **one** candidate it is that one. With **several** it takes a **free** one (no open task), and when none is free the one with the **least work**: the fewest open tasks (not completed), then the fewest estimated hours, then the first in the plan (stations) or by name (people). The tasks of the same batch count too, so they spread. A step at no station leaves *any station*, and a department with nobody leaves the task without a person. The preview has a **Station** and an **Operator** column. For tasks that were made before, when the list has nothing new to make, the dialog shows **Choose the station of N and the operator of M open tasks that have none**: it fills only the open tasks that have no station or nobody assigned. No migration.
- **Planned counts the last step only:** the *Planned* column and the task editor's "still missing" count only the tasks at the last step of an item's route (or with no step), because the same pieces go from step to step. A part with three steps and three tasks of 6 shows 6 of 6, not 18.

## Who may do what (permissions in the logic layer)
The pages hide a button from a role that may not press it, and the function that does the work refuses too (`merp/permissions.py`): the second lock, so a slip in a page cannot
let the wrong role delete a job or change the setups. A call is checked for the person named by `by` (their role is read from the database at that moment) or, when no one is named,
for the person signed in to the session; a person who is switched off is refused; a call with nobody acting (a test, a script) is the application's own and is allowed. The
sentence of the refusal reaches the screen. Administrators only: deleting, cancelling or reopening a job, reopening a task, voiding a label, erasing the history of an item, the
steps, roles, stations, cutting rules, materials and the departments of people in Setups, passwords of other people (anybody may set their own) and the backup. The office
(administrator or supervisor): deleting a task, a scope or items. What an operator does at a task is unchanged. The saves of Setups > Employees and Accounts are checked the same way (`merp/people.py`). Deleting a job asks for its job number to be typed, and erasing the history of
parts asks for the word `erase` (`ui.confirm(..., type_to_confirm=...)`).

## Backup (Setups > Backup)
An administrator presses **Prepare a backup** and downloads one ZIP: a CSV per table, read in one snapshot so the tables agree, and `manifest.json` (when, the migrations the
database had run, every table with its columns and number of rows). It holds jobs, tasks, parts, stock, lots, labels, people's names and the audit log. It does **not** hold
sign-in sessions, and the password column holds the marker `!not-in-backup`. Each download is written in the audit log, the page says when the last one was made, and
Setups > Health asks for a new one after 30 days (`backup.STALE_DAYS`). The CSVs open in a spreadsheet, which is how one erased job can be looked up.

**Restore** (`tools/restore_backup.py`, run by a person who looks after the app, with `DATABASE_URL` set): `python tools/restore_backup.py merp-backup-DATE.zip --replace-everything
[--admin USERNAME]`. It deletes everything in that database and loads the file instead, in one transaction (all or nothing), in an order the foreign keys accept, sets the id counters
past the loaded rows and checks every table's row count. The database must have run every migration the backup had (the tool starts the schema first). Everybody is signed out and
the chosen administrator gets a temporary password, printed once, that must be changed at the first sign-in; the other accounts are set again in the Accounts page. A test restores
a busy database into itself and compares every row. This is a safety copy, not the first remedy: to undo the last hours or days, use the database host's own history first (in the
Neon console: the project, then Restore or Branches, a time before the mistake). How far back that reaches depends on the Neon plan: look it up once and write it down. Nothing
here has been run against the real Neon database or Community Cloud.

## Database changes (migrations)
`merp/schema.sql` is the baseline (safe to run again). Later changes are numbered files in `merp/migrations/` (`002_time_entries.sql`, ...) run **once each, in order, in one
transaction** at start-up (under an advisory lock, so two servers starting together do not collide) and remembered in `schema_migrations`. **Take a backup before the first
start with a new migration.** Add a change as the next number; never edit one that has run.

## Speed (why opening a job was slow)
Every tap on a Streamlit page runs the whole script again, and each database read is a round trip to Neon. Opening a job used to run the script **twice** (the tap, then a `st.rerun()` to show the job) with about a dozen reads each time.
- A row of the lists (`ui.item_list(open_key=...)`) and the Back button now set the screen in the button's **callback**, so a tap runs the script **once**.
- `db.df` keeps a read for **5 seconds** (`db.READ_TTL`) and **any write drops all kept reads** (an event on the engine sees every statement that is not a read, also the ones the services send), so what you just saved is always shown. Reads that use `now()` (timers) and the polling `live.current_version` are never kept. Someone else's change shows after at most 5 seconds on a server that is not shared; the live refresh still works.

- **One round trip per read (the 5-second wait):** the cost of a page is its number of database round trips times the distance to Neon. A plain read used to cost **four** trips: a ping (`pool_pre_ping`), `BEGIN`, the query,
  and `ROLLBACK` when the connection went back to the pool; a tap runs about twenty reads, so about eighty trips. Now: reads (`db.df`, `db.df_fresh`, `db.read_scalar`, all through `db.read_connection()`) run in **autocommit**, so there is no
  BEGIN and no ROLLBACK; a connection is **tested only when it has been unused for 5 seconds** (`db.PING_AFTER`; Neon closes idle ones), not at every checkout; and a read whose connection turns out to be dead (closed by the server a moment
  after its last use) is **run once more on a fresh one** (`db._read`), so nobody sees an error for it. Writes are unchanged (`get_engine().begin()`: one transaction, rolled back as a whole). Measured with a proxy that adds 40 ms per trip:
  opening a job 2.4-3.5 s before, about 1.0 s now; back to all jobs 1.9 s, now 0.44 s. `pd.read_sql` is also `pd.read_sql_query` now (the first one runs an extra catalog query to check whether the text is a table name).
  Rules for new code: a read that runs on every tap uses `db.df`, `db.df_fresh` or `db.read_scalar`, never `db.scalar` / `db.one` (those open a transaction); do not add `pool_pre_ping`.
- **Big lists (measured on a database with 200 jobs, 4,800 tasks, 24,000 parts and 120,000 counts):** a page costs what it draws, so the lists only draw what is on screen.
  - **Materials** reads the made list (`items.stock_df`, every counted part of every scope) **only when its Parts, Sub-assemblies or Assemblies tab is open**; the numbers on the tabs
    come from `items.level_counts()`, one small query. Opening the raw-material tab went from 1.6 s to 0.14 s. `stock_df` also fills its in-process columns in one go (it used to set
    one cell at a time), so the Parts tab went from 1.9 s to 0.6 s.
  - **`ui.item_list`** builds the cells of the rows on screen only (30 at a time, "Show more" for the rest); the whole list is read only to search it.
  - **My work** draws the department queue 20 tasks at a time ("Show 20 more", most urgent first) and looks up the materials, pieces and clocks of those tasks only. With a long queue it went from 1.9 s to 1.0 s.
  - **Jobs & tasks** reads the customer and project lists when the Add job / Edit job form opens, not on every run.
  - **Indexes** (migration 020) on every column that points at another table and had none (the tasks of a scope, the tasks of a person, the labels of a job, the notifications of a task, who did it in the audit log ...).
    A test (`tests/test_migrations.py`) fails when a new reference column has no index and is not listed as left out on purpose.
  - Rules for new code: do not build the cells or run a heavy query for a tab or a section the person has not opened; pandas `df.at[...]` in a loop over thousands of rows is slow, build a list and assign the column once.
- **Actions run once (no double blink):** Start, Pause, Resume, Mark as done, Claim, Save assignees, material add/remove, Reopen job, Open job and the rows of the lists are
  button **callbacks** (`on_click`). Streamlit runs a callback *before* it draws the page again, so a tap runs the page once and shows the result. The old way (do the work
  after the click, then `st.rerun()`) ran the whole page twice: two blinks, and seconds on a slow database. A message for a refused action (a task before this one is not
  finished, a material that could not be added) is kept in `_flash_err` and shown on that run. Rules for new code: do the work in an `on_click` callback and read widget values
  from `st.session_state[key]`; use `st.rerun()` only inside a dialog or form that has to close. Not converted yet (rare admin actions): Accounts (unlock, switch off, activate),
  the batch department save in Setups, and the confirm dialogs (they close with one rerun).

## Sign-in and sessions
- **The session lives in the browser only, never in the address** (14 days at most, 4 days without use). It is a random token, kept in the cookie `merp_session`
  and, as a second copy, in the browser's own storage (`localStorage`, key `merp_session`). The address bar never carries a token: older versions put one in
  `?s=...`, which let anyone who saw the link sign in as that person. That parameter is now ignored and removed from the address.
  **Why two copies:** some hosts, Streamlit Community Cloud among them, strip cookies from the connection the app reads, so after a reload the app could not see the
  cookie and everybody was signed out. After a reload the app reads the cookie first; if it is not there, a small component (`auth._bridge`) hands back the stored
  token and the person is signed in without typing anything (the page stays hidden for a moment, 3 seconds at most, so the sign-in form does not flash). Signing out
  clears both. Both copies are written from the page, so neither can be HttpOnly: a script that runs in the page could read them (which is why text people type is escaped before it is shown).
  The token is random and only its hash is stored in the database, and the database ends it at 14 days or after 4 idle days, whatever the browser
  still holds.
- **Every click is checked against the database.** Switching an account off, *signing out everywhere* (a password reset does that) or changing a role or department
  takes effect on that person's next click, not when they next reload (`auth.require_login` / `auth._check_session`).
- **Wrong passwords:** every 5th wrong password in a row locks the account, for 1, 2, 4, 8 and then 15 minutes at most; a right password resets the count, and
  an administrator can unlock on the Accounts page. An unknown username, a wrong password and a locked account get **the same message** (and the password is
  checked in all three cases, so the time taken tells nothing). Limit: nothing stops someone who knows a username from keeping its account locked; an address-based
  limit belongs in front of the app (the reverse proxy).
- **The first administrator needs a setup code** when one is set: `setup_code` in the app's secrets, or the `SETUP_CODE` environment variable. Without it the
  empty installation says so on the screen, and whoever opens it first becomes the administrator. Two people pressing the button together still make one account.

## The menu and Setups
The side menu has three groups: **Work**, **Reference** (Employees, Departments, Materials, Reports) and, for administrators, **Settings** (Setups, Accounts, Audit log).
All pages are always listed (none behind *View more*).

In **Setups** the tabs are the lists that are set up (Materials, Departments, Stations, Steps, Employees, Assignment). **Health** and **Backup** are general tools and
are separate buttons beside the page title. **Setups opens on Health** every time you tap it in the menu; "Edit in Setups" and the
**Open ...** buttons of Health still go to their own section. In **Materials**, **Levels, categories, substrates** is a button beside **Add material** (which only lets you choose from the lists). It opens a screen that
shows every level with its categories and their substrates, and how many materials use each one. On each line: **+** adds under it, the pencil renames it
(materials stay filed under it) and the bin deletes it. An entry that a material uses is not deleted; the window names the materials. Deleting an unused level or
category also deletes what is under it, and one level always stays. Only an administrator can change the lists, and the audit log records it. The starting
entries (Raw material, Sheet, Steel and so on) are written into a new database only, so what you rename or delete stays that way.

## Audit log
**Settings > Audit log** (administrators) lists who did what and when, Toronto time: sign-ins, locked accounts, accounts added / changed / switched off / unlocked /
deleted, passwords set, employees, departments and materials added or changed, jobs cancelled / reopened / deleted, tasks reopened / deleted, and the shop plan saved
or reset. Filter by action, person and period. Table `audit_log` (`merp/audit.py`: `audit.record(action, entity, id, detail)`); the name of the person is kept even if the
account is deleted later. Stock changes are in the stock ledger.

## Stock ledger
Every change of a material's stock is one row of `stock_movements` (receipt, issue, task use, put back, opening balance; signed quantity, who, when, task, reason), written
in the same transaction as the change of `raw_materials.stock_qty`, so the stock always equals the sum of its movements (`services.move_stock`). The first start after this
update writes the stock of every material as an **opening balance**. On **Materials**, the new **History** tab shows a material's movements; **Adjust stock now needs a
reason or reference** (delivery note, count ...). An administrator sees a warning if a stock number was changed outside MERP (it no longer matches its history).
- **Stock may go below zero** (the work was done): the Finish menu warns when the quantity typed is more than is in stock, and after finishing a message says which material
  is now below zero and that the count should be checked; the Materials list marks it *Below zero* and the Overview counts it as low stock.
- **Reopen task** (administrators; *More* on a finished task): undoes *Mark as done*. The task becomes **Paused** with its time kept, and the material it used goes back into
  stock (a `task_reopen` movement); finish it again when it is really done.
  - **What happens to the parts and the labels is asked** (`screens/reopen_ui.py`) when the task counted parts or assemblies, or made a skid label; a task with neither gets the plain question as before.
    The dialog lists what the task counted (made, scrapped, used, and the stock of each now and if taken back) and its live skid labels, and asks two things:
    - **The counts: keep or take back.** *Keep* (the default) leaves the pieces in stock and the task goes on from those counts when it is finished again (only the difference is written, so nothing counts twice).
      *Take back* cancels every count of the task with new cancelling rows in `item_movements` (the old rows stay, like every correction), so the stock of those items is what it was before the task, and the
      task starts counting from zero. If later tasks already used some of those pieces the dialog warns that stock would go below zero (it is allowed, as it is everywhere else); what the task *used* is put back too.
    - **The labels: keep or void.** *Keep* leaves them valid. *Void* marks the task's skid labels voided (`skids.voided_at/voided_by/void_reason`, migration 008): they stay in **Materials > Labels**
      with a *Voided* chip and, when opened, a red notice (who, when, why) and a **VOIDED · DO NOT USE** band on the label; they are no longer offered for printing again. The barcode is already stuck on a skid,
      so a label is never deleted. Choosing *take back* sets *void* as the labels' default, because the old label's part numbers are no longer right; each can be changed.
    - An optional **reason** is kept with the voided labels, in the stock-correction rows and in the audit log (`task.reopen`: parts kept or taken back, how many counts, labels kept or voided and which).
- **Deleting** a finished task, or a job with finished tasks, also puts the material they used back into stock (ledger and audit log say so), so a deletion no longer leaves
  stock reduced for work that no longer exists.

## Material sizes (millimeters or inches)
**Setups > Materials > Add material** (and the material's own page) has a **Size unit** choice, **Millimeters (mm)** or **Inches (in)**. The **Thickness, Length and Width** boxes are typed in that unit and their labels follow the choice at once; the size is shown with its unit in the materials lists, in *Receive material* and on the lot label (for example `3 x 1220 x 2440 mm` or `0.125 x 48 x 96 in`). The three boxes are text boxes that take a **number or a fraction**: `0.125`, `1/8`, `1 1/2` or `1-1/2` (a unit word or an inch mark after it is ignored: `3/4"`, `48 in`); a typed `1,5` is 1.5. Anything else shows an error under the box and saves nothing. When the material is opened again, a size in inches that is a whole number of 64ths comes back as a fraction (0.125 as `1/8`); lists and labels show decimals (`util.parse_size` and `util.format_size`). The numbers are never converted: changing the unit of a material changes how the numbers it already has are read, so retype them. Materials that existed before stay in millimeters (column `raw_materials.size_unit`, migration 017, which also keeps four decimals, so 1/16 in = 0.0625 is not rounded). The **Unit** box next to it is what the stock is counted in (kg, sheet, pcs) and is a different thing.

## Material lots (receiving and scanning)
**Materials > Receive material** records a delivery: material, quantity (the whole delivery: a crate of 100 sheets is 100), supplier, delivery note or PO, notes. It becomes a **lot** with its
own code (`LT000123`) and barcode label (`screens/lots_ui.py`, `labels.lot_label_html`), and goes into stock at the same time. One label per delivery, whatever its size.
- **Taking material:** on **My work > Materials > Take from a lot** the task holder scans the label (a keyboard-style scanner types the code; or type it), says how much they take, and it
  comes out of that lot and the material's stock **at that moment**, before or after the task has started. A material the task did not list is added to it as the person's own addition.
  A lot may go below zero (the work was done); the person is told. **Put some back** undoes a scan. Only people assigned to the task, and not once it is finished.
- **Finishing:** the *Finish task* boxes start at what was taken from lots (or at the planned quantity when nothing was scanned, as before). Only the difference moves at that moment:
  extra used comes out of the material's unlabelled stock; less than was taken goes back to the lot. Reopening, cancel-and-reset and deleting a task or job give lot material back to its lot.
- **Stock that is not in a lot** (counted before lots existed, or adjusted by hand) is *unlabelled*; the material's **Lots** tab offers to make a lot and a label from it, so it can be scanned too.
- **Ledger:** `stock_movements.lot_id` ties each movement to its lot (kinds `lot_draw`, `lot_return`, `relabel`); a lot's quantity left is the sum of its rows, and the material's stock is still the sum of all rows.
- Not built yet (waiting for your decisions): offcuts, and the label of the parts a finished task makes. Scanning with a phone camera comes with phase 4.

## Time zone
"Today" is the date **in Toronto** (`util.today()`, `America/Toronto`; set `SHOP_TIMEZONE` to change it), not the server's: a task due today is late from the next day
in Toronto, and the barcode label shows the Toronto date. Times on screen (audit log, stock history, last sign-in) are Toronto time (`util.local`). SQL gets today's date as a
parameter (`:today`) instead of `CURRENT_DATE`, which is the database server's date.

## Tests
```bash
pip install -r requirements-dev.txt
createdb merp_test                                   # an empty database whose name ends in _test: its tables are emptied before each test
TEST_DATABASE_URL=postgresql://localhost/merp_test python -m pytest -q
ruff check app.py merp views tests tools
```
`tests/test_services.py` (stock ledger, reopen, deletes, job and task rules, audit log, time zone), `tests/test_auth.py` (sessions checked every time, lockouts, setup),
`tests/test_time.py` (per-person clock, man-hours), `tests/test_lots.py` (lots and scanning), `tests/test_notifications.py`, `tests/test_export.py`, `tests/test_migrations.py`,
`tests/test_pages.py` (every page opens for each role, the sign-in page, a switched-off account, with Streamlit's `AppTest`). Without `TEST_DATABASE_URL` the database tests are
skipped. `.github/workflows/ci.yml` runs the same on every pull request against a PostgreSQL service. `requirements.txt` holds exact versions (the ones the tests ran on, the
same file in GitHub's run and on Community Cloud), so a deploy cannot pick up a newer release by surprise. `.github/dependabot.yml` has Dependabot propose updates as pull
requests every Monday (at most 3 open; patch updates grouped), and the tests run on each; nothing merges by itself. Streamlit's minor and major versions are left out of it:
the page CSS reaches into Streamlit's own markup, so try a new one in a copy of the app before raising the pin. `requirements-dev.txt` pins pytest and ruff. The font (Archivo, SIL Open Font License) is served from `static/fonts`
(`server.enableStaticServing` in `.streamlit/config.toml`), so the page contacts no other host.

## Setup
```bash
pip install -r requirements.txt
cp .streamlit/secrets.toml.example .streamlit/secrets.toml   # paste your Neon URL
streamlit run app.py
```
Tables are created automatically on first start (`merp/schema.sql`).
On first run you'll be asked to create the admin account (set `setup_code` in the secrets first, see *Sign-in and sessions*).
Alternatively set the `DATABASE_URL` environment variable. On Streamlit Community Cloud, put the
same `[database]` block in the app's Secrets.

## Layout
- `app.py`: sign-in and the role-based menu (the menu of each role is the `MENU` literal; a test reads it).
- `merp/`: the logic. It never draws and never imports `screens/` or `views/` (`tests/test_structure.py` checks it). `db.py` (connection, migrations), `auth.py`,
  `permissions.py`, `audit.py`, `live.py`, `notifications.py`, `services.py` (jobs, tasks, the clock, labels), `stock.py` (the stock ledger and materials) and `lots.py` (material lots), both still reachable as `services.<name>`,
  `items.py` (parts, recipes, the tree) and `item_counts.py` (counting what a task made, used and scrapped; reachable as `items.<name>`), `steps.py`, `generate.py`, `drawings.py`, `boards.py`, `health.py`,
  `backup.py`, `skid.py`, `labels.py`, `label_book.py` (the list of labels), `catalog.py` (material levels and substrates), `shop_plan.py` (the plan and its stations as data),
  `people.py` (the saves of accounts, employees and departments, each behind a guard), `queries/` (every question a page asks the database, one module per topic; it only reads),
  `export.py`, `schema.sql`, `migrations/`. A few of them read the signed-in person, the secrets or the cache from Streamlit (listed in the structure test); the rest work without it.
- `screens/`: everything that draws and is used by more than one page: `ui.py` (helpers every page uses; its stylesheet is `styles.py`, its colours and gauges `gauges.py`, its HTML escaping `markup.py`, all still reachable as `ui.<name>`), `items_ui.py` (a scope's list and the tree editor),
  `item_dialogs.py` (paste, tree builder, Read drawings, Generate tasks, Edit item), `task_items_ui.py` (what a task makes and uses, counting, the Finish box), `lots_ui.py`, `label_ui.py`, `label_book_ui.py`,
  `reopen_ui.py`, `stock_ui.py`, `catalog_ui.py`, `shop_layout_ui.py` (the plan editor and the Overview plan), `shop_editor.py` (its component, in `components/shop_editor/`).
- `views/`: one file per page. A page draws and calls functions; it does not write SQL (a test checks it): reads come from `merp.queries`, saves from the logic modules.
- `tests/`: the pytest suite. `static/fonts/`: the font. `assets/`: the shop plan drawing. `tools/`: the restore tool and the plan builder.
