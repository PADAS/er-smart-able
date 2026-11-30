-- Files attached to an observation (SMART's observation_attachment: a photo taken on the form, a
-- signature, a document), run after build_browser_data.sql and only when the backup has the table.
-- They sit in the filestore with the waypoint's own files: under the patrol for a patrol's
-- waypoint, under the incident for an independent incident. The browser shows them with their
-- waypoint's, so k is 'wp' and id the waypoint.
COPY (
  SELECT 'wp' AS k, g.wp_uuid AS id,
         'attachments/' || w.ca_uuid ||
           CASE WHEN wp.patrol_uuid IS NOT NULL THEN '/patrol/' || wp.patrol_uuid ELSE '/incidents/' || w.uuid END ||
           '/' || a.filename AS p
  FROM 'parquet/observation_attachment.parquet' a
  JOIN 'parquet/wp_observation.parquet' o ON o.uuid = a.obs_uuid
  JOIN 'parquet/wp_observation_group.parquet' g ON g.uuid = o.wp_group_uuid
  JOIN 'parquet/waypoint.parquet' w ON w.uuid = g.wp_uuid
  LEFT JOIN wp_patrol wp ON wp.wp_uuid = w.uuid
  WHERE wp.patrol_uuid IS NOT NULL OR w.source = 'INDINC'
  ORDER BY g.wp_uuid, a.filename
) TO 'site/data/observation_attachments.json' (FORMAT json, ARRAY true);
