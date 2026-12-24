/* Same-origin Swagger UI initialization; no OAuth or external validator. */
window.addEventListener("DOMContentLoaded", () => {
  window.ui = SwaggerUIBundle({
    url: new URL("./openapi.json", window.location.href).href,
    dom_id: "#swagger-ui",
    deepLinking: true,
    showExtensions: true,
    showCommonExtensions: true,
    presets: [SwaggerUIBundle.presets.apis],
    layout: "BaseLayout",
    validatorUrl: null,
    oauth2RedirectUrl: null,
    persistAuthorization: false,
    queryConfigEnabled: false,
  });
});
