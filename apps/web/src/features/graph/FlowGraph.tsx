import { useEffect, useRef } from "react";
import cytoscape from "cytoscape";
import type { Graph } from "../../api/client";

export function FlowGraph({ graph, root, selected, onSelect }: {
  graph: Graph; root: string; selected?: string; onSelect?: (id: string) => void;
}) {
  const container = useRef<HTMLDivElement>(null);
  const instance = useRef<cytoscape.Core | null>(null);
  const select = useRef(onSelect);
  select.current = onSelect;

  useEffect(() => {
    if (!container.current) return;
    const cy = cytoscape({
      container: container.current, minZoom: 0.18, maxZoom: 3, wheelSensitivity: 0.22,
      style: [
        { selector: "node", style: { label: "data(label)", width: 58, height: 38, color: "#163c31",
          "font-family": "Arial", "font-size": 13, "font-weight": 700, "text-valign": "center",
          "background-color": "#bcd4c5", "border-color": "#54816d", "border-width": 2 } },
        { selector: "node[kind = 'device']", style: { shape: "round-rectangle", width: 47, height: 32,
          "background-color": "#efc7a5", "border-color": "#aa633e" } },
        { selector: "node[kind = 'ip']", style: { shape: "diamond", "background-color": "#b1b5c7" } },
        { selector: "node.root", style: { color: "#ffffff", "background-color": "#234d41", "border-color": "#aacbbb", "border-width": 5 } },
        { selector: "edge", style: { width: 2, "curve-style": "bezier", "line-color": "#a3ada5",
          "target-arrow-color": "#85968d", "target-arrow-shape": "triangle", label: "data(label)",
          "font-size": 11, color: "#435650", "text-background-color": "#f5f6f0", "text-background-opacity": 1,
          "text-background-padding": "3px" } },
        { selector: "edge[kind = 'USED_DEVICE'], edge[kind = 'CONNECTED_FROM_IP']",
          style: { "line-style": "dashed", "line-color": "#b18e69", "target-arrow-color": "#b18e69" } },
        { selector: "edge.found", style: { width: 3, "line-color": "#498878", "target-arrow-color": "#498878" } },
        { selector: "edge.inspected", style: { width: 5, "line-color": "#b84d32", "target-arrow-color": "#b84d32",
          color: "#983d24", "font-weight": 700, "z-index": 10 } },
      ],
    });
    instance.current = cy;
    cy.on("tap", "edge", event => select.current?.(event.target.data("evidence_ids")[0]));
    const resize = new ResizeObserver(() => { cy.resize(); cy.fit(cy.elements(), 36); });
    resize.observe(container.current);
    return () => { resize.disconnect(); cy.destroy(); instance.current = null; };
  }, []);

  useEffect(() => {
    const cy = instance.current;
    if (!cy) return;
    const short = (id: string) => id.replace(/^L[a-f0-9]{12}-/, "");
    const previous = new Map(cy.nodes().map(n => [n.id(), { ...n.position() }] as const));
    const sameRoot = previous.has(root);
    cy.elements().remove();
    cy.add([
      ...graph.nodes.map(n => ({ data: { ...n, label: short(n.label) }, classes: n.id === root ? "root" : "" })),
      ...graph.edges.map(e => ({ data: { ...e, label: short(e.id) }, classes: graph.highlight_edge_ids.includes(e.id) ? "found" : "" })),
    ]);
    cy.layout({ name: "breadthfirst", directed: false, roots: [root], spacingFactor: 1.4,
      transform: (_node, p) => ({ x: p.y * 1.9, y: p.x * 0.60 }),
      padding: 36, fit: false, avoidOverlap: true }).run();
    if (sameRoot) {
      cy.nodes().forEach(n => { const pos = previous.get(n.id()); if (pos) n.position(pos); });
    }
    cy.fit(cy.elements(), 36);
  }, [graph, root]);

  useEffect(() => {
    const cy = instance.current;
    if (!cy) return;
    cy.edges().removeClass("inspected");
    if (selected) cy.getElementById(selected).addClass("inspected");
  }, [selected, graph]);

  function zoom(factor: number) {
    const cy = instance.current;
    if (cy) cy.zoom({ level: cy.zoom() * factor, renderedPosition: { x: cy.width() / 2, y: cy.height() / 2 } });
  }

  return <div className="graph-wrap">
    <div className="canvas" ref={container} role="img" aria-label="Sơ đồ dòng tiền và các liên kết theo hồ sơ" />
    <div className="zoom"><button onClick={() => zoom(1.3)} aria-label="Phóng to">+</button>
      <button onClick={() => zoom(1 / 1.3)} aria-label="Thu nhỏ">−</button>
      <button onClick={() => instance.current?.fit(undefined, 36)}>Vừa khung</button></div>
  </div>;
}
