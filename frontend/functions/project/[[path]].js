export function onRequestGet({ request, next }) {
  const url = new URL(request.url);
  const legacy = /^\/project\/(?!play\/?$)([a-zA-Z0-9_-]{1,128})(\/play)?\/?$/.exec(url.pathname);
  if (!legacy) return next();
  url.pathname = legacy[2] ? "/project/play/" : "/project/";
  url.searchParams.set("id", legacy[1]);
  return Response.redirect(url, 308);
}
