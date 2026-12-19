"""Six existing tools plus image analysis using the official MCP SDK's stdio transport.

This process never owns Capture One state or a UIA worker; the per-user owner
outlives MCP client reconnects. The core performs capability/target validation.
"""
from __future__ import annotations

import hashlib
import io
import json
import os
from pathlib import Path
from typing import Any, Literal

from mcp.server.fastmcp import FastMCP, Image
from mcp.types import CallToolResult, TextContent
from pydantic import StrictInt

from .client import call
from .formatting import compact_response
from .owner import state_directory
from .guidance import MCP_INSTRUCTIONS
from . import __version__

mcp = FastMCP("Capture One AI", instructions=MCP_INSTRUCTIONS)
# FastMCP otherwise reports the SDK version as this application's version.
mcp._mcp_server.version = __version__


def _call(command: str, **fields) -> dict[str, Any]:
    result = call({"command": command, **{key: value for key, value in fields.items() if value is not None}})
    return compact_response(result, command=command, action=fields.get("action"))


@mcp.tool()
def context() -> dict[str, Any]:
    """Read application, target, capabilities, shared editing workflow and unresolved operations."""
    return _call("context")


@mcp.tool()
def read(fields: list[str] | None = None, module: str | None = None,
         modules: list[str] | None = None, target: dict[str, Any] | None = None) -> dict[str, Any]:
    """Read native parameters with provenance, module guidance/units and an observation token.

    Read fields=[] for target/preview without loading adjustment parameters. Read module=...
    before edits. Parameter targets are absolute, not deltas; skip modules without a visible purpose.
    """
    return _call("read", fields=fields, module=module, modules=modules, target=target)


@mcp.tool()
def adjust(target: dict[str, Any] | None = None, module: str | None = None,
           patch: dict[str, Any] | None = None, observation_token: str | None = None,
           request_id: str | None = None, batch: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    """Apply one qualified numeric or structured module using its exact observed module token.

    Mac also implements curves, levels, Basic/Advanced mixer and color balance on
    registered Image and local-layer candidates. Check each capability's live qualification.
    Local layers also support exposure, white balance and HDR. Select the exact
    layer_ref, then read the desired module again. Layer opacity is an integer
    1..100; disable with enabled=false. Reset/paste also work on local layers,
    subject to module_actions qualification. Numeric paste rejects unset source
    values and never converts null to zero. Paste copies parameters, not masks.
    Mac paste supports numeric modules, curves, levels, color balance and the
    complete Color Editor within the same instance, Session and processing engine.
    Color Editor paste includes Skin Tone, requires complete saved snapshots and
    nine explicit Basic sectors in the source. Mac reset writes measured
    neutral values, not custom camera defaults; White Balance is excluded.
    With the native Mac bridge, Color Editor Basic/Advanced/Skin share native model reads/writes; complete neutral reset includes Skin. Without it reset covers Basic/Advanced only.
    For a Mac batch, omit single-edit fields and supply batch with 1..16 objects,
    each containing target, module, patch, observation_token from prior candidate reads.
    Items run serially, stop at the first failure and retain separate operation records.
    The batch is not atomic and leaves selection on the last processed candidate.
    Mac masks support qualified AI creation, fill at density=1, clear, copy and
    Luma Range; first Luma write adds an Add submask, not an intersection.
    Copy returns a new destination mask UUID: use the fresh returned layer_ref.
    Use native preview to judge the edited photograph; a configured Mac bridge also returns kind=mask for whole-layer coverage.
    A configured Mac bridge also handles create_subject/create_background,
    invert, full fill and clear using the same actions. Invert/fill/clear require
    whole-parent selection (-1). Composite/Luma parent inversion is refused; it
    never silently inverts a child or rasterizes the result. Simple raster,
    constant, linear and radial masks share invert. AI creation keeps C1 feature checks.
    Mac also exposes clear_luma_range, feather and refine;
    use capabilities for their supported mask types, ranges and live qualification.
    With the matching bridge, Basic/Advanced/Skin, layer duplicate/move, mask
    combine/combine_ai and submask selection/deletion run through native model
    commands without visible tools or pointer input. Without a bridge, optional
    explicitly enabled Mac AX adds Skin update of seven fields in one
    existing range, combine_ai {mode:add|subtract|intersect,kind:subject|background},
    select_submask {index} and delete_submask {index}. Skin controls or Layers must
    be visible; expand the parent before selecting children. read(module) returns
    module_capability with current availability; context skin_availability set to
    requires_module_read means read color_mixer to check. Official native modules
    remain independent of this UI option. A configured Mac native bridge creates
    linear/radial gradients on empty adjustment layers or updates the geometry of
    an existing same-type simple gradient, preserving layer UUID and adjustments,
    using the same complete normalized RAW coordinate patch. Mac preview-to-RAW map_points is unavailable.
    The broader structured routes below describe Windows; check
    context.capabilities before requesting any operation on either platform.

    Windows Face Skin: check context capabilities first. On a registered copy's
    Background, read(module='retouch') detects eligible faces. Only one face:
    adjust module retouch with {even_skin?,blemish_removal?} in 0..100.
    Positive values exclude neck. Check native detail preview after adjustment.
    On a masked adjustment layer of a qualified copy, read and adjust module
    local_detail with {clarity?,structure?} in -100..100, negative for softer texture.

    For an isolated spot, layers {action:'create_heal'}, then read masks on
    that Heal layer and use masks {action:'heal_point',source:{x,y},destination:{x,y},size}.
    Use absolute RAW pixels via map_points, size 5..64. Verify the native detail;
    a new arrow alone does not prove that the visible spot was removed.

    Structured modules: curves {channel,points:[[x,y],...]}; color_mixer
    {mode:'basic',color,hue?,saturation?,lightness?} or
    {mode:'advanced'|'skin',action:'add'|'update'|'remove',rgb? ,index?,hue?,saturation?,lightness?,smoothness?,uniformity_hue?,uniformity_saturation?,uniformity_lightness?,enabled?,inverted?};
    levels {channel,input_black?,input_white?,midtone?,output_black?,output_white?}; color_balance
    {wheel,x?,y?,lightness?}; layers {action,layer_ref?,creation_operation_id?,opacity?};
    masks {action:'create_subject'|'create_background'}.
    Layers also support rename {layer_ref,name}, set_enabled {layer_ref,enabled},
    duplicate {layer_ref,name?}, move {layer_ref,index}; index is zero-based excluding Background.
    Masks on the selected adjustment layer: invert, clear, fill {density:0..1},
    copy {source_layer} replaces the entire mask; combine {source_layer,mode:add|subtract|intersect};
    feather {radius:0..300}; linear_gradient {start:[x,y],stop:[x,y],midpoint:0.01..0.99};
    radial_gradient {center:[x,y],radius_x,radius_y,falloff:0..1,angle:-360..360,inverted:bool};
    luma_range {shadow,shadow_falloff,highlight,highlight_falloff,radius,sensitivity,inverted}.
    Gradient coordinates/radii use normalized RAW dimensions, not rotated viewer coordinates.
    Luma endpoints 0..255 ordered shadow_falloff<=shadow<=highlight<=highlight_falloff,
    radius 0..300, sensitivity 0..100. select_submask {index} uses the native indexes returned
    by masks read; -1 selects the whole mask. Brush/gradient operations follow C1's selected
    submask semantics. Luma range replaces existing luma components, preserving the other masks.
    Each color module also accepts {action:'reset'} (C1 defaults) or
    {action:'paste',source_observation_token} (a saved complete read of the same module).
    Read the destination module before applying; source snapshot may belong to another layer/photo.
    Native qualification remains required. No presets or style files are created.
    Scalar parameters, levels, all mixers, color wheels and curves share
    the C1 internal model endpoint for Background and the selected adjustment layer.
    Select a layer then re-read the module; target.layer binds every write to that layer.
    Native AI masks use AutoMaskingManager without requiring the tool panel to be visible.
    Levels endpoints use 0..255, midtone -1..1. Advanced H/S/L limits are
    +/-30, -100..200, +/-100; Skin +/-5, +/-30, +/-10. Smoothness 1..30;
    Skin uniformity 0..100. Advanced/Skin may also update hue_low/high and
    saturation_low/high: signed offsets from the source color, low<=-2,
    high>=2, hue span<=359 degrees. Skin has one range. Read gives current
    native ranges and indexes; no screenshot or UI color picking is required.
    """
    return _call("adjust", target=target, module=module, patch=patch,
                 observation_token=observation_token, request_id=request_id, batch=batch)


@mcp.tool()
def images(action: Literal["list", "create_candidate", "prepare_edit", "select", "next", "previous", "prepare_adjustments", "prepare_tool"],
           target: dict[str, Any] | None = None, observation_token: str | None = None,
           request_id: str | None = None, edit_mode: Literal["copy", "original"] | None = None,
           variant_id: StrictInt | None = None,
           variant_uuid: str | None = None, scope: Literal['filtered','all'] = 'filtered',
           offset: StrictInt = 0, limit: StrictInt = 200, collection_token: str | None = None,
           tool: Literal["curves", "levels", "color_mixer", "color_balance", "layers", "masks"] | None = None) -> dict[str, Any]:
    """List the active native collection (including offscreen photos), or select by variant_uuid.

    Follow next_offset with the same collection_token. next/previous follow the filtered collection.
    create_candidate clones the selected variant. prepare_edit requires explicit edit_mode:
    copy clones and registers a copy; original (Windows) registers the current variant
    without cloning or changing photo parameters, only when the user authorized editing it.
    Both modes require a fresh photo observation and unique request_id. Read again afterward.
    Original means the currently selected version, not a reset or an unedited RAW.
    Mac supports create_candidate and select by the observed integer variant_id; these
    document/process-scoped script IDs are not UUIDs. Mac list pages the current
    collection; next/previous use Capture One's official change-selection command.
    """
    return _call("images", action=action, target=target, observation_token=observation_token,
                 request_id=request_id, edit_mode=edit_mode, variant_id=variant_id, variant_uuid=variant_uuid, tool=tool,
                 scope=scope,offset=offset,limit=limit,collection_token=collection_token)


@mcp.tool(structured_output=False)
def preview(target: dict[str, Any], observation_token: str,
            action: Literal["prepare", "render", "restore_destination", "capture", "map_points"] = "render",
            kind: Literal["native", "mask", "render", "viewer"] = "native",
            max_size: StrictInt = 1600, preview_id: str | None = None,
            points: list[dict[str, float]] | None = None,
            detail_center: dict[str, Any] | None = None,
            direction: Literal['preview_to_raw','raw_to_preview'] = 'preview_to_raw',
            request_id: str | None = None) -> CallToolResult:
    """Windows default native renders current C1 adjustments without export or focus.

    A configured Mac native bridge renders current C1 adjustments directly to PNG,
    including kind=mask for the whole selected adjustment-layer composite, without
    export or focus. It is version-qualified and never silently falls back on failure.
    With no bridge configured, explicit Capture Pilot configuration remains a JPEG
    whole-image source and stops/restores its temporary service after each call.
    Mac map_points remains unavailable; gradient requests use normalized RAW coordinates.

    kind=mask renders the selected layer's whole composite mask. max_size is 128..1600.
    map_points maps {x,y} pixel-edge coordinates using C1's nonlinear transform; use the
    same kind/max_size and returned preview_id. Divide RAW x/y by raw_dimensions to make
    normalized gradient coordinates. A changed photo, layer or revision invalidates the id.
    If native.detail_center is supported, pass detail_center={x,y} in absolute RAW
    pixels from map_points for a native 1:1 square of max_size pixels. Keep the
    same center and size for map_points. Does not change the photo crop.
    Windows retains only the most recent native preview job and eight PNG cache files.
    Legacy kind=render exports, kind=viewer/action=capture samples the display.
    """
    result = _call("preview", target=target, observation_token=observation_token,
                   action=action, kind=kind, max_size=max_size, preview_id=preview_id,
                   points=points,direction=direction,detail_center=detail_center,request_id=request_id)
    return _preview_content(result)


def _analysis_proxy(data: bytes, artifact: dict, archive: Path) -> tuple[bytes, dict]:
    """Resize only for visual analysis; never modify or replace the C1 render."""
    from PIL import Image as PillowImage, ImageOps

    with PillowImage.open(io.BytesIO(data)) as original:
        icc = original.info.get("icc_profile")
        source_size = original.size
        frame = ImageOps.exif_transpose(original).convert("RGB")
        frame.thumbnail((1600, 1600), PillowImage.Resampling.LANCZOS, reducing_gap=3.0)
        stream = io.BytesIO()
        options = {"format": "JPEG", "quality": 90, "subsampling": 0, "optimize": True}
        if icc:
            options["icc_profile"] = icc
        frame.save(stream, **options)
        proxy_data, size = stream.getvalue(), frame.size
    digest = hashlib.sha256(proxy_data).hexdigest()
    directory = archive / "analysis-proxies"
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / f"{digest}.jpg"
    try:
        with path.open("xb") as output:
            output.write(proxy_data)
            output.flush()
            os.fsync(output.fileno())
    except FileExistsError:
        if path.is_symlink() or hashlib.sha256(path.read_bytes()).hexdigest() != digest:
            raise ValueError("Existing analysis proxy does not match its hash")
    is_render = artifact.get("source") == "capture_one_export"
    provenance = {"actual_render_path" if is_render else "actual_capture_path": artifact["path"]}
    return proxy_data, {"status": "available", "source": "analysis_proxy", "path": str(path.resolve()),
                        "sha256": digest, "derived_from_sha256": artifact["image"]["sha256"],
                        "derived_from_source": artifact.get("source"), **provenance,
                        "format": "JPEG", "bytes": len(proxy_data),
                        "width": size[0], "height": size[1],
                        "original_width": source_size[0], "original_height": source_size[1],
                        "icc_preserved": bool(icc), "original_render_preserved": is_render,
                        "transform": "EXIF orientation; Lanczos resize to maximum 1600 pixels; JPEG quality 90",
                        "limits": ("Analysis proxy only; use the full C1 render for pixel-level inspection." if is_render
                                   else "Display-capture proxy only; current-render completion and ICC are not verified.")}


def _preview_content(result: dict[str, Any]) -> CallToolResult:
    """Deliver a labelled proxy from a hash-checked render or separately scoped display capture."""
    result = dict(result)
    images = []
    artifact = result.get("result", {})
    if (result.get("status") == "completed" and isinstance(artifact, dict)
            and artifact.get("source") in {"capture_one_export", "viewer_capture", "capture_one_native_render", "capture_one_native_mask", "capture_one_pilot_render"}):
        try:
            path = Path(artifact["path"])
            native=artifact['source'] in {'capture_one_native_render','capture_one_native_mask','capture_one_pilot_render'}
            archive = (state_directory() / ('native-previews' if native else "renders" if artifact["source"] == "capture_one_export"
                                            else "viewer-captures")).resolve()
            if not path.resolve().is_relative_to(archive) or path.is_symlink():
                raise ValueError("Preview is outside its source-specific owner archive")
            if path.stat().st_size > 128 * 1024 * 1024:
                raise ValueError("Render exceeds the analysis input size limit")
            data = path.read_bytes()
            if hashlib.sha256(data).hexdigest() != artifact["image"]["sha256"]:
                raise ValueError("Render changed after owner verification")
            if native:
                image_format = 'jpeg' if artifact['source'] == 'capture_one_pilot_render' else 'png'
                result['image_delivery']={'status':'available','source':artifact['source'],'path':str(path),
                    'sha256':artifact['image']['sha256'],'format':image_format.upper(),'transform':'none'}
                images.append(Image(data=data,format=image_format).to_image_content())
            else:
                proxy, delivery = _analysis_proxy(data, artifact, archive)
                result["image_delivery"] = delivery
                images.append(Image(data=proxy, format="jpeg").to_image_content())
        except (OSError, KeyError, TypeError, ValueError) as error:
            result["image_delivery"] = {"status": "unavailable", "message": str(error)}
    return CallToolResult(content=[TextContent(type="text", text=json.dumps(result, ensure_ascii=False)), *images],
                          structuredContent=result)


@mcp.tool()
def operations(action: Literal["get", "list", "reconcile"],
               operation_id: str | None = None, request_id: str | None = None) -> dict[str, Any]:
    """Read full logs or reconcile current evidence without dispatching recovery writes."""
    return _call("operations", action=action, operation_id=operation_id, request_id=request_id)


@mcp.tool(structured_output=False)
def analyze_image(action: Literal['refresh','status','get','reference','clear_reference','open_window'] = 'refresh',
                  source: Literal['native','file'] = 'native', path: str | None = None,
                  target: dict[str, Any] | None = None, roi: list[float] | None = None,
                  analysis_id: str | None = None, reference_id: str | None = None,
                  color_space: Literal['srgb','adobe_rgb','display_p3'] | None = None,
                  precision: Literal['exact','display'] = 'exact',
                  view: Literal['waveform','parade','histogram','vectorscope'] | None = None,
                  include_vectorscope: bool = False,
                  analysis_scope: Literal['image','active_layer'] | None = None,
                  include_histograms: bool = False,
                  include_image: Literal['none','preview','waveform','parade','histogram','vectorscope'] = 'none') -> CallToolResult:
    """Analyze the entire C1 rendered crop (never screen/viewport), or an explicit image file.

    Returns structured RGB/Yprime/linear-Y percentiles, endpoint ratios and horizontal zone values.
    ROI uses normalized IMAGE edges [left,top,right,bottom]. Encoded signal is 0..100%, NOT IRE.
    color_space selects actual ICC conversion to sRGB, Adobe RGB (1998), or Display P3.
    Native photo pixels require confirmed sRGB output from the updated bridge.
    Untagged external files are assumed sRGB; a wider target cannot recover missing gamut.
    Read freshness.state: stale/waiting/failed must not be treated as current adjustments.
    analysis_id binds all numbers and optional image to one snapshot. reference pins an existing
    ID; compare via reference_id on refresh/get. Same photo/crop/policy/ROI required.
    precision=exact (default) uses up to 1600 pixels per edge. The live window uses display
    samples up to 640 pixels. To get a window ID pass precision=display explicitly; get never
    upgrades its pixels. Refresh with precision=exact for a separate detailed snapshot.
    status checks revision without rendering. Histograms are
    opt-in exact bin counts. First version uses 8-bit previews and explicit ICC assumptions;
    near-white ratios do not diagnose recoverability of RAW highlights. Native reads preserve
    existing instance/document/variant/layer checks. This tool never edits or exports photos.
    open_window explicitly opens/reuses the human viewer; optional view selects its chart.
    It only acknowledges a launch request, not a fresh image. Other actions need no open window.
    include_vectorscope returns chroma coordinates, 36 hue bins and a skin hue reference.
    analysis_scope=active_layer restricts all statistics/scopes to the current native layer mask,
    weighted by grayscale coverage (feathering retained), intersected with ROI. Background means
    whole image. Default image preserves the old contract. Empty masks return freshness=empty,
    never whole-image fallback. Pixels are final composite colors, not isolated layer colors.
    This reference is not skin detection; use an image ROI for relevant pixels. The vectorscope
    image returns the same numerical summary, with no large density matrix in the response.
    """
    result = call({"command":"analyze_image",**{k:v for k,v in locals().copy().items() if v is not None}})
    images=[]
    artifact=result.get('artifact')
    if artifact:
        try:
            root=(state_directory()/'analysis').resolve()
            file=Path(artifact['path'])
            if file.is_symlink() or file.resolve().parent not in {root,root/'display'}:
                raise ValueError('Analysis artifact is outside its cache')
            data=file.read_bytes()
            if hashlib.sha256(data).hexdigest()!=artifact['sha256']:
                raise ValueError('Analysis artifact hash mismatch')
            images.append(Image(data=data,format='png').to_image_content())
        except (OSError,KeyError,ValueError) as error:
            result['image_error']=str(error)
    return CallToolResult(content=[TextContent(type='text',text=json.dumps(result,ensure_ascii=False)),*images],
                          structuredContent=result)


def main():
    mcp.run(transport="stdio")


if __name__ == "__main__":
    main()
