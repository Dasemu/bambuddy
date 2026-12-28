import * as THREE from 'three';
import { OrbitControls } from 'three/examples/jsm/controls/OrbitControls.js';
import { RoomEnvironment } from 'three/examples/jsm/environments/RoomEnvironment.js';
import { TransformControls } from 'three/examples/jsm/controls/TransformControls.js';
import { isOffBed, objectBox } from './geometry';
import { paintState } from './paint';
import type { Bed, EditorObject, Part } from './types';

export type Tool = 'select' | 'move' | 'rotate' | 'scale' | 'face' | 'cut';

export interface ViewportEvents {
  onSelect: (id: number | null) => void;
  /** The user let go of the handles: the object's new place. */
  onTransform: (id: number, matrix: THREE.Matrix4) => void;
  /** A face was clicked with the "lay on face" tool; its direction in plate space. */
  onFace: (id: number, normal: THREE.Vector3) => void;
}

const DEFAULT_COLOR = '#00ae42';
const PAINT_STATES = 32;

/** The 3D view: draws the objects and turns the mouse into events. It holds no
 *  state of the edit; the page tells it what to show. */
export class Viewport {
  private readonly renderer: THREE.WebGLRenderer;
  private readonly scene = new THREE.Scene();
  private readonly camera = new THREE.PerspectiveCamera(45, 1, 1, 5000);
  private readonly orbit: OrbitControls;
  private readonly handles: TransformControls;
  private readonly plate = new THREE.Group();
  private readonly models = new THREE.Group();
  private readonly outline = new THREE.Box3Helper(new THREE.Box3(), 0xffffff);
  private readonly cutSheet: THREE.Mesh<THREE.PlaneGeometry, THREE.MeshBasicMaterial>;
  private readonly geometries = new Map<Part, THREE.BufferGeometry>();
  private readonly materials = new Map<string, THREE.MeshStandardMaterial>();
  private readonly resize: ResizeObserver;
  private readonly container: HTMLElement;
  private readonly events: ViewportEvents;
  private objects: EditorObject[] = [];
  private colors: string[] = [];
  private selected: number | null = null;
  private tool: Tool = 'select';
  private bed: Bed = { x: 256, y: 256, z: 256 };
  private down: { x: number; y: number } | null = null;
  private frame = 0;

  constructor(container: HTMLElement, events: ViewportEvents) {
    this.container = container;
    this.events = events;
    this.renderer = new THREE.WebGLRenderer({ antialias: true, alpha: true });
    this.renderer.setPixelRatio(Math.min(window.devicePixelRatio, 2));
    container.appendChild(this.renderer.domElement);
    this.renderer.domElement.style.touchAction = 'none';

    this.scene.background = new THREE.Color(0x1f2326);
    const environment = new THREE.PMREMGenerator(this.renderer);
    this.scene.environment = environment.fromScene(new RoomEnvironment(), 0.04).texture;
    this.scene.environmentIntensity = 0.55;
    environment.dispose();
    const sun = new THREE.DirectionalLight(0xffffff, 1.6);
    sun.position.set(-150, -250, 400);
    this.scene.add(sun);

    // Millimetres with Z up, as slicers have it.
    this.camera.up.set(0, 0, 1);
    this.orbit = new OrbitControls(this.camera, this.renderer.domElement);
    this.orbit.addEventListener('change', this.draw);

    this.handles = new TransformControls(this.camera, this.renderer.domElement);
    this.handles.addEventListener('change', this.draw);
    this.handles.addEventListener('dragging-changed', (event) => {
      this.orbit.enabled = !event.value;
      const object = this.handles.object;
      if (!event.value && object) {
        object.updateMatrix();
        this.events.onTransform(object.userData.id as number, object.matrix.clone());
      }
    });
    this.handles.addEventListener('objectChange', () => this.updateOutline());

    this.cutSheet = new THREE.Mesh(
      new THREE.PlaneGeometry(1, 1),
      new THREE.MeshBasicMaterial({ color: 0x38bdf8, transparent: true, opacity: 0.35, side: THREE.DoubleSide, depthWrite: false }),
    );
    this.cutSheet.visible = false;
    this.outline.visible = false;
    this.scene.add(this.plate, this.models, this.handles.getHelper(), this.outline, this.cutSheet);

    this.renderer.domElement.addEventListener('pointerdown', this.onDown);
    this.renderer.domElement.addEventListener('pointerup', this.onUp);
    this.resize = new ResizeObserver(() => this.fit());
    this.resize.observe(container);
    this.fit();
    this.setBed(this.bed);
    this.home();
  }

  dispose(): void {
    cancelAnimationFrame(this.frame);
    this.resize.disconnect();
    this.handles.detach();
    this.handles.dispose();
    this.orbit.dispose();
    for (const geometry of this.geometries.values()) geometry.dispose();
    for (const material of this.materials.values()) material.dispose();
    this.clearPlate();
    this.cutSheet.geometry.dispose();
    this.cutSheet.material.dispose();
    this.outline.dispose();
    this.scene.environment?.dispose();
    this.renderer.dispose();
    this.renderer.domElement.remove();
  }

  private readonly draw = (): void => {
    if (this.frame) return;
    this.frame = requestAnimationFrame(() => {
      this.frame = 0;
      this.renderer.render(this.scene, this.camera);
    });
  };

  private fit(): void {
    const { clientWidth: width, clientHeight: height } = this.container;
    if (!width || !height) return;
    this.renderer.setSize(width, height);
    this.camera.aspect = width / height;
    this.camera.updateProjectionMatrix();
    this.draw();
  }

  /** Look at the whole plate from the front. */
  home(): void {
    const { x, y } = this.bed;
    const size = Math.max(x, y);
    this.look(new THREE.Vector3(x / 2, y / 2, size * 0.1), new THREE.Vector3(-0.25, -1, 0.75), size * 1.75);
  }

  /** Look closely at one object, or at the plate without one. */
  focus(object: EditorObject | undefined): void {
    if (!object) return this.home();
    const sphere = objectBox(object).getBoundingSphere(new THREE.Sphere());
    this.look(sphere.center, this.camera.position.clone().sub(this.orbit.target), Math.max(sphere.radius, 5) * 3.2);
  }

  private look(target: THREE.Vector3, direction: THREE.Vector3, distance: number): void {
    this.orbit.target.copy(target);
    this.camera.position.copy(target).addScaledVector(direction.normalize(), distance);
    this.orbit.update();
    this.draw();
  }

  private clearPlate(): void {
    for (const child of this.plate.children) {
      const drawn = child as THREE.Mesh | THREE.LineSegments;
      drawn.geometry.dispose();
      (drawn.material as THREE.Material).dispose();
    }
    this.plate.clear();
  }

  setBed(bed: Bed): void {
    this.bed = bed;
    this.clearPlate();
    const sheet = new THREE.Mesh(
      new THREE.PlaneGeometry(bed.x, bed.y),
      new THREE.MeshBasicMaterial({ color: 0x2f353a, polygonOffset: true, polygonOffsetFactor: 2, polygonOffsetUnits: 2 }),
    );
    sheet.position.set(bed.x / 2, bed.y / 2, -0.05);
    const lines: number[] = [];
    for (let x = 0; x <= bed.x; x += 10) lines.push(x, 0, 0, x, bed.y, 0);
    for (let y = 0; y <= bed.y; y += 10) lines.push(0, y, 0, bed.x, y, 0);
    const grid = new THREE.LineSegments(
      new THREE.BufferGeometry().setAttribute('position', new THREE.Float32BufferAttribute(lines, 3)),
      new THREE.LineBasicMaterial({ color: 0x4b545b }),
    );
    const volume = new THREE.LineSegments(
      new THREE.EdgesGeometry(new THREE.BoxGeometry(bed.x, bed.y, bed.z)),
      new THREE.LineBasicMaterial({ color: 0x4b545b }),
    );
    volume.position.set(bed.x / 2, bed.y / 2, bed.z / 2);
    this.plate.add(sheet, grid, volume);
    this.draw();
  }

  private material(slot: number, selected: boolean, off: boolean, solid: boolean): THREE.Material {
    const color = off ? '#ef4444' : this.colors[slot - 1]?.slice(0, 7) || DEFAULT_COLOR;
    const key = `${color}|${selected}|${solid}`;
    let material = this.materials.get(key);
    if (!material) {
      material = new THREE.MeshStandardMaterial({
        color,
        roughness: 0.65,
        flatShading: true,
        side: THREE.DoubleSide,
        emissive: selected ? 0xffffff : 0x000000,
        emissiveIntensity: selected ? 0.12 : 0,
        ...(solid ? {} : { transparent: true, opacity: 0.35, depthWrite: false }),
      });
      this.materials.set(key, material);
    }
    return material;
  }

  /** One geometry per part, its triangles sorted by painted colour. */
  private geometry(part: Part): THREE.BufferGeometry {
    let geometry = this.geometries.get(part);
    if (geometry) return geometry;
    geometry = new THREE.BufferGeometry();
    geometry.setAttribute('position', new THREE.BufferAttribute(part.positions, 3));
    const painted = part.paint.paint_color;
    if (painted?.size) {
      const states = new Uint8Array(part.indices.length / 3);
      for (const [triangle, value] of painted) states[triangle] = Math.min(paintState(value), PAINT_STATES - 1);
      const counts = new Uint32Array(PAINT_STATES);
      for (const state of states) counts[state]++;
      const starts = new Uint32Array(PAINT_STATES);
      for (let s = 1; s < PAINT_STATES; s++) starts[s] = starts[s - 1] + counts[s - 1];
      const sorted = new Uint32Array(part.indices.length);
      const at = starts.slice();
      for (let t = 0; t < states.length; t++) {
        const to = at[states[t]]++ * 3;
        sorted[to] = part.indices[t * 3];
        sorted[to + 1] = part.indices[t * 3 + 1];
        sorted[to + 2] = part.indices[t * 3 + 2];
      }
      geometry.setIndex(new THREE.BufferAttribute(sorted, 1));
      for (let s = 0; s < PAINT_STATES; s++) if (counts[s]) geometry.addGroup(starts[s] * 3, counts[s] * 3, s);
    } else {
      geometry.setIndex(new THREE.BufferAttribute(part.indices, 1));
    }
    this.geometries.set(part, geometry);
    return geometry;
  }

  show(objects: EditorObject[], colors: string[], selected: number | null, tool: Tool): void {
    this.objects = objects;
    this.colors = colors;
    this.selected = selected;
    this.tool = tool;
    this.handles.detach();
    this.models.clear();
    const inUse = new Set<Part>();
    for (const object of objects) {
      const group = new THREE.Group();
      group.userData.id = object.id;
      object.matrix.decompose(group.position, group.quaternion, group.scale);
      const off = isOffBed(objectBox(object), this.bed);
      for (const part of object.parts) {
        inUse.add(part);
        const slot = part.extruder || object.extruder;
        const solid = part.subtype === 'normal_part';
        const geometry = this.geometry(part);
        const material = (s: number) => this.material(s, object.id === selected, off, solid);
        const mesh = new THREE.Mesh(
          geometry,
          geometry.groups.length
            ? Array.from({ length: PAINT_STATES }, (_, state) => material(state || slot))
            : material(slot),
        );
        group.add(mesh);
      }
      this.models.add(group);
      if (object.id === selected && (tool === 'move' || tool === 'rotate' || tool === 'scale')) {
        this.handles.attach(group);
        this.handles.setMode(tool === 'move' ? 'translate' : tool);
        // An object always stands on the plate, so it only moves along it.
        this.handles.showZ = tool !== 'move';
        this.handles.setSpace(tool === 'scale' ? 'local' : 'world');
      }
    }
    // Drop what no object uses any more; undoing builds it again.
    for (const [part, geometry] of this.geometries) {
      if (inUse.has(part)) continue;
      geometry.dispose();
      this.geometries.delete(part);
    }
    this.updateOutline();
  }

  private updateOutline(): void {
    const group = this.models.children.find((c) => c.userData.id === this.selected);
    this.outline.visible = !!group;
    if (group) this.outline.box.setFromObject(group);
    this.draw();
  }

  /** Show where the cut would go, or hide it. */
  showCut(plane: THREE.Plane | null, around?: THREE.Box3): void {
    this.cutSheet.visible = !!plane && !!around;
    if (plane && around) {
      const center = around.getCenter(new THREE.Vector3());
      const size = around.getSize(new THREE.Vector3()).length() * 1.1;
      plane.projectPoint(center, this.cutSheet.position);
      this.cutSheet.quaternion.setFromUnitVectors(new THREE.Vector3(0, 0, 1), plane.normal);
      this.cutSheet.scale.set(size, size, 1);
    }
    this.draw();
  }

  private readonly onDown = (event: PointerEvent): void => {
    this.down = event.button === 0 && !this.handles.dragging ? { x: event.clientX, y: event.clientY } : null;
  };

  private readonly onUp = (event: PointerEvent): void => {
    const start = this.down;
    this.down = null;
    // A drag turns the view or moves the handles; only a click picks.
    if (!start || this.handles.dragging || Math.hypot(event.clientX - start.x, event.clientY - start.y) > 4) return;
    const rect = this.renderer.domElement.getBoundingClientRect();
    const pointer = new THREE.Vector2(
      ((event.clientX - rect.left) / rect.width) * 2 - 1,
      -((event.clientY - rect.top) / rect.height) * 2 + 1,
    );
    const ray = new THREE.Raycaster();
    ray.setFromCamera(pointer, this.camera);
    const hit = ray.intersectObjects(this.models.children, true)[0];
    const id = hit?.object.parent?.userData.id as number | undefined;
    if (id !== undefined && hit.face && this.tool === 'face') {
      const normal = hit.face.normal.clone();
      const toPlate = new THREE.Matrix3().getNormalMatrix(hit.object.matrixWorld);
      normal.applyMatrix3(toPlate).normalize();
      // Faces of a mirrored object, or seen from inside, point the other way.
      if (hit.object.matrixWorld.determinant() < 0) normal.negate();
      this.events.onFace(id, normal);
      return;
    }
    this.events.onSelect(id ?? null);
  };

  /** A picture of the plate's objects, for the file's preview. */
  async snapshot(size = 512): Promise<Uint8Array | null> {
    if (!this.objects.length) return null;
    const box = new THREE.Box3();
    for (const object of this.objects) box.union(objectBox(object));
    const sphere = box.getBoundingSphere(new THREE.Sphere());
    const camera = new THREE.PerspectiveCamera(30, 1, 1, 10000);
    camera.up.set(0, 0, 1);
    camera.position
      .copy(sphere.center)
      .addScaledVector(new THREE.Vector3(-0.5, -1, 0.6).normalize(), Math.max(sphere.radius, 1) / Math.sin(Math.PI / 12));
    camera.lookAt(sphere.center);

    const hidden = [this.plate, this.outline, this.cutSheet, this.handles.getHelper()].filter((o) => o.visible);
    for (const o of hidden) o.visible = false;
    // The selection's highlight does not belong in the picture either.
    const lit = [...this.materials.values()].filter((m) => m.emissiveIntensity > 0);
    const glow = lit.map((m) => m.emissiveIntensity);
    for (const m of lit) m.emissiveIntensity = 0;
    const background = this.scene.background;
    this.scene.background = null;
    const old = this.renderer.getSize(new THREE.Vector2());
    const ratio = this.renderer.getPixelRatio();
    try {
      this.renderer.setPixelRatio(1);
      this.renderer.setSize(size, size, false);
      this.renderer.setClearColor(0x000000, 0);
      this.renderer.render(this.scene, camera);
      // Read before the browser clears the canvas for the next frame.
      const url = this.renderer.domElement.toDataURL('image/png');
      return Uint8Array.from(atob(url.slice(url.indexOf(',') + 1)), (c) => c.charCodeAt(0));
    } finally {
      for (const o of hidden) o.visible = true;
      lit.forEach((m, i) => (m.emissiveIntensity = glow[i]));
      this.scene.background = background;
      this.renderer.setPixelRatio(ratio);
      this.renderer.setSize(old.x, old.y);
      this.draw();
    }
  }
}
