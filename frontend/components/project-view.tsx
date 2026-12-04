"use client";

import { AnimatePresence, motion } from "motion/react";
import { useEffect, useState } from "react";
import { getTrailerProject } from "@/lib/api";
import type { ProjectSnapshot } from "@/lib/types";
import { useMotionPreference as useReducedMotion } from "@/lib/use-motion-preference";
import { StudioPremiere } from "./studio-premiere";
import { StudioScreening } from "./studio-screening";
import { Premiere } from "./premiere";
import { ScreeningRoom } from "./screening-room";
import { useProjectEvents } from "@/lib/use-project-events";

export function ProjectView({ id }: { id: string }) {
  const { snapshot, error, notFound, connection, retry } = useProjectEvents(id);
  const reduceMotion = Boolean(useReducedMotion());
  if (notFound) return <LegacyProjectView id={id} />;

  return (
    <div className="min-h-dvh">
      <AnimatePresence mode="wait">
        <motion.main
          id="main-content"
          key={snapshot?.output ? "premiere" : "screening"}
          initial={reduceMotion ? false : { opacity: 0, y: 8 }}
          animate={{ opacity: 1, y: 0 }}
          exit={reduceMotion ? undefined : { opacity: 0, y: -6 }}
          transition={{ duration: reduceMotion ? 0 : 0.32 }}
        >
          {snapshot?.output && snapshot.status === "complete" ? (
            <StudioPremiere output={snapshot.output} sourceUrl={snapshot.source_url} projectId={id} showBuildLog={snapshot.can_view_terminal !== false} />
          ) : (
            <StudioScreening project={snapshot} error={error} connection={connection} onRetry={retry} />
          )}
        </motion.main>
      </AnimatePresence>
    </div>
  );
}

export function LegacyProjectView({ id }: { id: string }) {
  const [project, setProject] = useState<ProjectSnapshot | null>(null);
  const [error, setError] = useState("");
  const [attempt, setAttempt] = useState(0);
  useEffect(() => {
    let active = true;
    let timer: number;
    async function load() {
      try {
        const snapshot = await getTrailerProject(id);
        if (!active) return;
        setProject(snapshot);
        if (snapshot.status === "queued" || snapshot.status === "running") timer = window.setTimeout(load, 2000);
      } catch (cause) {
        if (active) setError(cause instanceof Error ? cause.message : "Trailer could not be loaded.");
      }
    }
    void load();
    return () => { active = false; window.clearTimeout(timer); };
  }, [id, attempt]);

  return project?.output && project.status === "complete"
    ? <Premiere project={project} />
    : <ScreeningRoom project={project} error={error} connection={project ? "live" : "connecting"}
        onRetry={() => { setError(""); setAttempt((current) => current + 1); }} />;
}
