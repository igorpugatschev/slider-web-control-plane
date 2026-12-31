export function opencodeV2Plugin(id, createHooks) {
  return {
    id,
    server: createHooks,
    async setup(context) {
      const hooks = await createHooks({
        client: {
          tool: context.tool,
          app: {
            async log({ body }) {
              const level = ["debug", "info", "warn", "error"].includes(body.level) ? body.level : "info";
              console[level](`[${body.service}] ${body.message}`, body.extra);
            },
          },
        },
        directory: context.location.directory,
        worktree: context.location.directory,
      });
      if (hooks["chat.message"]) {
        await context.session.hook("prompt", (event) => hooks["chat.message"](
          { sessionID: event.sessionID },
          { parts: [{ type: "text", text: event.prompt.text }] },
        ));
      }
      if (hooks["experimental.chat.system.transform"]) {
        await context.session.hook("context", async (event) => {
          const output = { system: [] };
          await hooks["experimental.chat.system.transform"]({ sessionID: event.sessionID }, output);
          event.system.push(...output.system.map((text) => ({ type: "text", text })));
        });
      }
      for (const phase of ["before", "after"]) {
        const hook = hooks[`tool.execute.${phase}`];
        if (!hook) continue;
        await context.tool.hook(`execute.${phase}`, async (event) => {
          const input = { tool: event.tool, sessionID: event.sessionID, args: event.input };
          if (phase === "before") {
            const output = { args: event.input };
            await hook(input, output);
            event.input = output.args;
          } else if (event.status === "completed") {
            await hook(input, { ...event.result, output: event.result.content });
          }
        });
      }
    },
  };
}
