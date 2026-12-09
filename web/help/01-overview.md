# Overview

smart-able takes a SMART conservation-area backup or export, extracts it so you can browse it here, and loads it into an EarthRanger site. The steps, in order:

1. **Upload** a SMART system backup zip, a zipped SMART Desktop install folder, or a Conservation Area export. The dataset belongs to you; share it with colleagues afterwards from its dataset page.
2. **Extract** runs as a background job for a few minutes. It reads the database, writes a browsable site for each conservation area, and publishes a migration bundle for each one. The dataset list refreshes itself while the job runs.
3. **Browse** the extracted data from the dataset page (**Browse** on its Overview, or the views under **Data** in the sidebar): patrols, waypoints, observations, the data model, and the quirks the extraction found.
4. **Register a site**: an EarthRanger host and an API token. The token is checked before it is saved. See *Sites and tokens*.
5. **Load** a conservation area into a site from the dataset page, on its Overview, or under **Loads** in the sidebar. A load first produces a plan of everything it would write; you confirm the plan, and the run writes it. Where the site needs something only a person can do, the run stops and tells you what. See *Loading a dataset* and *When a load stops*.

Everything you upload, extract and load is shared only with the people you share it with. EarthRanger support staff can also view datasets and sites, to help with a migration; they cannot change them or load data. Deleting a dataset deletes its extracted data, bundles and load records; it never removes anything from EarthRanger.

The uploaded backup itself is stored for a limited time (30 days on the hosted app) and then deleted automatically. The dataset page shows the date, and the dataset's owner can delete the backup sooner. The extracted data is not affected: it stays until the dataset is deleted. To extract again after the backup has gone, upload it again from the dataset's **Backup** tab. You can also upload a newer backup of the same SMART database there: it replaces the stored one, and the dataset is extracted again from it. The loads listed for the dataset stay. While the backup is stored, you and the people you share the dataset with can download it from the **Backup** tab. It is the whole SMART database, including its user accounts, so share a dataset only with people who may have that. Support staff cannot download it.

## From SMART: a backup or an export {#upload-file}

You need one file, not all three. The app accepts any one of these, as a single `.zip` file:

- **A Conservation Area export.** It holds one conservation area. SMART names it `SMART_<area identifier>_<date>.bak.zip`.
- **A SMART system backup.** SMART names it `SMART_<date>.bak.zip`. It holds every conservation area in that copy of SMART; you choose which to load later.
- **A zipped SMART Desktop folder.** Zip the whole folder SMART Desktop runs from, with SMART Desktop closed. Use this when you cannot run SMART to make an export or a backup.

Upload the `.zip` as it is. Do not unzip it, and do not upload a file from inside it.

## From SMART: data model files only {#model-only}

When all you have is what SMART's "export data model" produces, you do not need a backup. Choose **Data model files only** in the upload dialog and give the **Conservation area code**: use the code the area has in SMART, so that a full export of it, uploaded later, lands in the same place. Then choose one data model `.xml` and any number of configurable model `.xml` files, together, or one `.zip` holding them.

The dataset is listed as **Data model only**. It shows the **Data model** tab and no other: there are no patrols, waypoints or observations to browse, and none to load. **Download files** gives you back the files exactly as you uploaded them. A dataset's kind is set when it is made: a backup cannot be uploaded into it, and data model files cannot be uploaded into a backup dataset. To upload a backup of the same area, make a new dataset. See *Loading a dataset* for what a load of it does.
