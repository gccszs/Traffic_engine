"""Extract a planar graph from rendered street maps, in crop pixel coordinates."""

import numpy as np
from scipy import ndimage as ndi
from skimage.measure import approximate_polygon
from skimage.morphology import disk, skeletonize


def thin_streets(white, mask):
    """Recover narrow continuous strokes lost to opening, without growing lettering."""
    labels, count = ndi.label(white & ~mask, structure=np.ones((3, 3)))
    keep = np.zeros(count + 1, dtype=bool)
    sizes = np.bincount(labels.ravel())
    # At lower zoom, a service street can be just one pixel across. Use
    # principal axes so diagonal streets have the same width test as axial ones.
    for i, window in enumerate(ndi.find_objects(labels), 1):
        if sizes[i] < 8 or max(axis.stop - axis.start for axis in window) < 8:
            continue
        points = np.argwhere(labels[window] == i)
        across, along = np.linalg.eigvalsh(np.cov(points.T))
        keep[i] = across <= 1.5 and along > 6*across
    return ndi.binary_dilation(keep[labels])


def fill_glyphs(mask):
    """Fill small enclosed lettering while preserving blocks and ring interiors."""
    labels, _ = ndi.label(~mask)
    holes = np.bincount(labels.ravel()) < 100
    holes[np.unique(np.r_[labels[0], labels[-1], labels[:, 0], labels[:, -1]])] = False
    return mask | holes[labels]


def outlined_motorways(pink, light):
    """Isolate OSM-style motorway fills only if a dark casing supports a separation."""
    labels, n = ndi.label(pink)
    if not n:
        return np.zeros_like(pink)
    # Evaluate the outer border of each color patch independently. A pink
    # symbol or an unoutlined arterial is not sufficient evidence of a bridge.
    outline = ndi.maximum_filter(labels, footprint=disk(1)) * ~pink
    total = np.bincount(outline.ravel(), minlength=n+1)
    dark = np.bincount(outline[light < 160], minlength=n+1)
    keep = (np.bincount(labels.ravel(), minlength=n+1) >= 160) & (dark > .55*total)
    keep[0] = False
    if not keep.any():
        return np.zeros_like(pink)
    isolated = ndi.binary_closing(np.pad(keep[labels], 4, mode='edge'), structure=disk(2))
    return fill_glyphs(isolated)[4:-4, 4:-4]


def street_mask(image):
    """Separate road fills from the dominant map color, casings and fine labels."""
    rgb = np.asarray(image.convert('RGB'), dtype=np.int16)
    r, g, b = rgb.transpose(2, 0, 1)
    light = (3*r + 6*g + b) // 10
    background = int(np.bincount(light.ravel(), minlength=256).argmax())
    minimum = rgb.min(axis=2)
    neutral = rgb.max(axis=2) - minimum <= (55 if background < 130 else 32)
    white = minimum >= 247
    # On light street maps the second-brightest neutral color is often a
    # courtyard or sidewalk. Only use it if white strokes are absent.
    white_roads = 150 < background < 247 and white.mean() > .01
    pale = white if white_roads else neutral & (light >= background + (9 if background > 180 else 20))
    yellow = (r > 230) & (g > 230) & (b < 218) & (b > 150) & (np.abs(g-r) < 18)
    orange = (r >= 240) & (g >= 166) & (g < 231) & (b >= 115) & (g-b >= 18)
    pink = (r > 220) & (g > 127) & (g < 177) & (b > 140) & (b < 183) & (b-g > 3)
    isolated = outlined_motorways(pink, light)
    bright = pale | yellow | orange | pink
    dark = neutral & (light <= min(190, background - 25))
    # Remove thin text before measuring support. A dark street diagram often
    # also has bright anti-aliasing, and a light one can have dark outlines.
    def padded(mask):
        # Close small glyph cuts before opening, so text across a street does
        # not erode its entire width. Edge padding preserves boundary contacts.
        mask = np.pad(mask, 5, mode='edge')
        seeds = ndi.binary_erosion(mask, structure=disk(1))
        mask = ndi.binary_closing(mask, structure=disk(2))
        mask = ndi.binary_opening(mask, structure=disk(1))
        mask = ndi.binary_propagation(seeds & mask, mask=mask)
        return mask[5:-5, 5:-5]

    mask = padded(bright)
    if background > 230 or mask.mean() < .01:
        other = padded(dark)
        if other.sum() > mask.sum() * 2:
            mask = other
            white_roads = False
    mask = fill_glyphs(mask)
    labels, _ = ndi.label(mask)
    mask &= np.bincount(labels.ravel())[labels] >= 90
    if white_roads:
        mask |= thin_streets(white, mask)
    if isolated.any():
        mask &= ~ndi.binary_dilation(isolated)
    return mask, isolated


def pixel_graph(skeleton):
    """Use diagonal neighbors only when neither orthogonal step is available."""
    stride = skeleton.shape[1] + 2
    pixels = set(np.flatnonzero(np.pad(skeleton, 1)).tolist())
    if len(pixels) > 65000:
        raise ValueError('选区纹理过密，无法可靠提取路网。请缩小选区或使用隐藏标注的道路底图。')
    graph = {}
    for i in sorted(pixels):
        near = [i+d for d in (-stride, -1, 1, stride) if i+d in pixels]
        for dy in (-stride, stride):
            for dx in (-1, 1):
                if i+dy+dx in pixels and i+dx not in pixels and i+dy not in pixels:
                    near.append(i+dy+dx)
        graph[i] = near
    return graph, stride


def trace_graph(mask, center_only):
    """Contract junction blobs, then walk each chain of degree-two pixels once."""
    height, width = mask.shape
    # Extend the crop so thinning does not retract a cut road into an apparent dead end.
    extended = np.pad(mask, 24, mode='edge')
    skeleton = skeletonize(extended, method='zhang')[24:-24, 24:-24]
    radii = ndi.distance_transform_edt(extended)[24:-24, 24:-24]
    graph, stride = pixel_graph(skeleton)

    def xy(i):
        return i % stride - 1, i // stride - 1

    def radius(i):
        x, y = xy(i)
        return radii[y, x]

    junctions = {i for i, near in graph.items() if len(near) >= 3}
    owner, centers = {}, {}
    # Oblique crosses can have two three-way forks a few pixels apart. Only
    # coalesce along the skeleton, never by proximity across parallel streets.
    for root in sorted(junctions):
        if root in owner:
            continue
        owner[root] = root
        cluster = [root]
        for i in cluster:
            if i not in junctions:
                continue
            for neighbor in graph[i]:
                chain = []
                prev, cur = i, neighbor
                while len(graph[cur]) == 2 and len(chain) < min(12, radius(i)):
                    chain.append(cur)
                    prev, cur = cur, next(v for v in graph[cur] if v != prev)
                if cur in junctions and owner.get(cur, root) == root:
                    for v in chain + [cur]:
                        if v not in owner:
                            owner[v] = root
                            cluster.append(v)
        centers[root] = tuple(round(sum(a)/len(a)) for a in zip(*(xy(i) for i in cluster)))
    for i, near in graph.items():
        if len(near) == 1:
            owner[i] = i
            centers[i] = xy(i)

    seen = set()

    def walk(start, neighbor):
        path = [start, neighbor]
        while path[-1] not in owner:
            prev, cur = path[-2:]
            path.append(next(v for v in graph[cur] if v != prev))
        seen.update(path)
        return path

    def chains():
        for start in sorted(owner):
            for neighbor in graph[start]:
                if neighbor in owner:
                    if owner[start] != owner[neighbor] and start < neighbor:
                        yield [start, neighbor]
                elif neighbor not in seen:
                    yield walk(start, neighbor)
        # Rings without any exits have no natural first node.
        for i in graph:
            if i not in seen and i not in owner and len(graph[i]) == 2:
                owner[i], centers[i] = i, xy(i)
                yield walk(i, graph[i][0])

    paths, clipped = [], []
    for chain in chains():
        a, b = owner[chain[0]], owner[chain[-1]]
        points = [centers[a], *(xy(i) for i in chain[1:-1]), centers[b]]
        if len(graph[a]) == len(graph[b]) == 1 and len(chain) < 28:
            continue
        half = float(np.median([radius(i) for i in chain]))
        if half > 25 or half < 1.5:
            continue
        if (len(graph[a]) == 1 or len(graph[b]) == 1) and len(chain) < max(10, 2.2*half):
            continue
        if a == b and len(chain) < max(30, 5*half):
            continue
        boundary = next(((x, y) for x, y in points if min(x, y, width-1-x, height-1-y) <= 1), None)
        if center_only and boundary is not None:
            clipped.append(boundary)
            continue
        # A self-link has no usable turn in the simulator. Split a closed ring
        # into thirds while retaining all the original arc samples.
        stops = [0, len(chain)//3, 2*len(chain)//3, len(chain)-1] if a == b else [0, len(chain)-1]
        for start, end in zip(stops, stops[1:]):
            # Thinning rounds the corners inside a junction. Fit the tangent
            # from the street outside that blob, avoiding artificial U-turns.
            inset = min(round(2 * half), (end-start)//3)
            first = start + inset if chain[start] in junctions else start + 1
            last = end - inset + 1 if chain[end] in junctions else end
            samples = [points[start], *points[max(first, start+1):min(last, end)], points[end]]
            line = approximate_polygon(np.asarray(samples), tolerance=1.6)
            if len(line) >= 2 and not np.array_equal(line[0], line[-1]):
                # Preserve the crop hit before simplifying the polyline: a
                # boundary pixel can disappear during polygon approximation.
                paths.append(([tuple(point) for point in line.tolist()], boundary is not None))
    return paths, clipped


def extract_centerlines(image, *, center_only=True):
    streets, isolated = street_mask(image)
    paths, clipped, reviews = [], [], []
    height = image.height
    for mask in (streets, isolated):
        if not mask.any() or mask.mean() > .65:
            continue
        lines, cuts = trace_graph(mask, center_only)
        if mask is isolated:
            reviews.extend(line[len(line)//2] for line, _ in lines)
        paths.extend(lines)
        clipped.extend(cuts)

    def flip(line):
        return [(x, height-1-y) for x, y in line]

    return [(flip(path), cut) for path, cut in paths], flip(clipped), flip(reviews)
