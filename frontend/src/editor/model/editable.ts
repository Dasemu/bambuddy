/** Files the editor can open. On its own, so that the pages that only link to
 *  the editor do not load three.js. */
export function isEditableFile(file: { filename: string; file_type?: string | null }): boolean {
  if (file.file_type?.toLowerCase().includes('gcode') || /\.gcode(\.|$)/i.test(file.filename)) return false;
  return /\.(3mf|stl|step|stp)$/i.test(file.filename);
}
