#include "rt.hpp"
#include "image_region.hpp"

#include <algorithm>
#include <array>
#include <cstdint>
#include <filesystem>
#include <fstream>
#include <iostream>
#include <limits>
#include <stdexcept>
#include <string>
#include <vector>

using namespace rt;

namespace {
constexpr uint32_t missId = std::numeric_limits<uint32_t>::max();

void storePfmValue(std::vector<float>& pixels, size_t pixel, Vec value, const char* channel) {
    const double maxFloat = double(std::numeric_limits<float>::max());
    for (int axis = 0; axis < 3; ++axis) {
        const double component = value[axis];
        if (!std::isfinite(component) || std::abs(component) > maxFloat)
            throw std::runtime_error(std::string(channel) + " AOV is not representable as finite float32");
        const float stored = static_cast<float>(component);
        if (component != 0 && stored == 0)
            throw std::runtime_error(std::string(channel) + " AOV underflows finite float32");
        pixels[pixel * 3 + size_t(axis)] = stored;
    }
}

void writeIds(const std::string& path, const std::vector<uint32_t>& ids) {
    std::ofstream out(path, std::ios::binary);
    if (!out) throw std::runtime_error("cannot write " + path);
    constexpr size_t chunkIds = 4096;
    std::array<unsigned char, chunkIds * 4> bytes{};
    for (size_t first = 0; first < ids.size(); first += chunkIds) {
        const size_t count = std::min(chunkIds, ids.size() - first);
        for (size_t i = 0; i < count; ++i) {
            const uint32_t id = ids[first + i];
            bytes[4 * i + 0] = static_cast<unsigned char>(id);
            bytes[4 * i + 1] = static_cast<unsigned char>(id >> 8);
            bytes[4 * i + 2] = static_cast<unsigned char>(id >> 16);
            bytes[4 * i + 3] = static_cast<unsigned char>(id >> 24);
        }
        out.write(reinterpret_cast<const char*>(bytes.data()), std::streamsize(count * 4));
    }
    if (!out) throw std::runtime_error("failed writing " + path);
}

void writeObjectCoverage(const std::string& path, const Scene& scene, const CameraFrame& camera,
                         int grid, Stats& stats, int regionX, int regionY,
                         int regionWidth, int regionHeight, bool cropOutput) {
    const size_t outputWidth = cropOutput ? size_t(regionWidth) : size_t(scene.width);
    const size_t outputHeight = cropOutput ? size_t(regionHeight) : size_t(scene.height);
    if (outputWidth * outputHeight > std::numeric_limits<uint32_t>::max())
        throw std::runtime_error("object coverage format supports at most UINT32_MAX pixels");
    std::ofstream out(path, std::ios::binary);
    if (!out) throw std::runtime_error("cannot write " + path);
    auto writeU32 = [&](uint32_t value) {
        const unsigned char bytes[4] = {static_cast<unsigned char>(value),
                                        static_cast<unsigned char>(value >> 8),
                                        static_cast<unsigned char>(value >> 16),
                                        static_cast<unsigned char>(value >> 24)};
        out.write(reinterpret_cast<const char*>(bytes), 4);
    };
    for (int outputY = 0; outputY < regionHeight; ++outputY) {
        for (int outputX = 0; outputX < regionWidth; ++outputX) {
            const int x = regionX + outputX;
            const int y = regionY + outputY;
            std::array<uint32_t, 256> hits;
            size_t hitCount = 0;
            for (int sy = 0; sy < grid; ++sy) {
                for (int sx = 0; sx < grid; ++sx) {
                    const Ray ray = cameraRay(camera, double(x) + (double(sx) + 0.5) / grid,
                                              double(y) + (double(sy) + 0.5) / grid);
                    Hit hit;
                    if (!scene.intersect(ray, hit, stats, false, false, HitAttributes::Full)) continue;
                    if (hit.primitive < 0 || size_t(hit.primitive) >= scene.primitives.size())
                        throw std::runtime_error("coverage intersection returned invalid primitive index");
                    hits[hitCount++] = static_cast<uint32_t>(hit.primitive);
                }
            }
            const size_t pixelIndex = cropOutput
                ? size_t(outputY) * size_t(regionWidth) + size_t(outputX)
                : size_t(y) * size_t(scene.width) + size_t(x);
            const uint32_t pixel = static_cast<uint32_t>(pixelIndex);
            std::sort(hits.begin(), hits.begin() + hitCount);
            for (size_t first = 0; first < hitCount;) {
                size_t end = first + 1;
                while (end < hitCount && hits[end] == hits[first]) ++end;
                writeU32(pixel);
                writeU32(hits[first]);
                writeU32(static_cast<uint32_t>(end - first));
                first = end;
            }
        }
    }
    if (!out) throw std::runtime_error("failed writing " + path);
}

void writePfmRows(const std::string& path, int width, int height, const std::vector<float>& pixels) {
    static_assert(sizeof(float) == 4, "PFM output requires float32");
    if (width <= 0 || height <= 0 || pixels.size() != size_t(width) * size_t(height) * 3)
        throw std::runtime_error("invalid PFM dimensions for " + path);
    std::ofstream out(path, std::ios::binary);
    if (!out) throw std::runtime_error("cannot write " + path);
    uint16_t endian = 1;
    const bool little = *reinterpret_cast<unsigned char*>(&endian) == 1;
    out << "PF\n" << width << " " << height << "\n" << (little ? "-1.0" : "1.0") << "\n";
    const size_t rowElements = size_t(width) * 3;
    for (int y = height - 1; y >= 0; --y) {
        const float* row = pixels.data() + size_t(y) * rowElements;
        out.write(reinterpret_cast<const char*>(row), std::streamsize(rowElements * sizeof(float)));
    }
    if (!out) throw std::runtime_error("failed writing " + path);
}

std::vector<float> cropRgb(const std::vector<float>& pixels, int canvasWidth, int canvasHeight,
                           int x, int y, int width, int height) {
    const size_t canvasPixels = size_t(canvasWidth) * size_t(canvasHeight);
    if (pixels.size() != canvasPixels * 3)
        throw std::runtime_error("RGB AOV source size does not match canvas dimensions");
    std::vector<float> cropped(size_t(width) * size_t(height) * 3);
    for (int row = 0; row < height; ++row) {
        const size_t src = (size_t(y + row) * size_t(canvasWidth) + size_t(x)) * 3;
        const size_t dst = size_t(row) * size_t(width) * 3;
        std::copy_n(pixels.begin() + std::ptrdiff_t(src), std::ptrdiff_t(size_t(width) * 3),
                    cropped.begin() + std::ptrdiff_t(dst));
    }
    return cropped;
}

void writeMetadata(const std::string& path, const Scene& scene, int coverageGrid,
                   int outputWidth, int outputHeight, bool regionEnabled,
                   int regionX, int regionY, int regionWidth, int regionHeight,
                   bool cropOutput) {
    std::ofstream out(path, std::ios::binary);
    if (!out) throw std::runtime_error("cannot write " + path);
    out << "{\n"
        << "  \"width\": " << outputWidth << ",\n"
        << "  \"height\": " << outputHeight;
    if (cropOutput)
        out << ",\n  \"region_output\": \"crop\",\n  \"canvas_width\": " << scene.width
            << ",\n  \"canvas_height\": " << scene.height;
    if (regionEnabled)
        out << ",\n  \"region\": {\"x\": " << regionX << ", \"y\": " << regionY
            << ", \"width\": " << regionWidth << ", \"height\": " << regionHeight << "}";
    out << ",\n"
        << "  \"sampling\": \"one pinhole camera ray through each pixel center\",\n"
        << "  \"id_format\": \"uint32 little-endian, headerless, row-major top-to-bottom\",\n"
        << "  \"miss_id\": 4294967295,\n"
        << "  \"material_id\": \"zero-based index in scene materials; hit material zero is stored as 0\",\n"
        << "  \"primitive_id\": \"zero-based index in scene primitives; hit primitive zero is stored as 0\",\n"
        << "  \"materials\": [";
    for (size_t i = 0; i < scene.materialNames.size(); ++i) {
        if (i) out << ", ";
        out << '"';
        for (unsigned char c : scene.materialNames[i]) {
            switch (c) {
            case '"': out << "\\\""; break;
            case '\\': out << "\\\\"; break;
            case '\b': out << "\\b"; break;
            case '\f': out << "\\f"; break;
            case '\n': out << "\\n"; break;
            case '\r': out << "\\r"; break;
            case '\t': out << "\\t"; break;
            default:
                if (c < 0x20) {
                    static constexpr char hex[] = "0123456789abcdef";
                    out << "\\u00" << hex[c >> 4] << hex[c & 15];
                } else out << static_cast<char>(c);
            }
        }
        out << '"';
    }
    out << "],\n"
        << "  \"primitive_objects\": [";
    for (size_t i = 0; i < scene.primitives.size(); ++i) {
        if (i) out << ", ";
        const std::string name = i < scene.primitiveObjects.size() ? scene.primitiveObjects[i] : std::string{};
        out << '"';
        for (unsigned char c : name) {
            switch (c) {
            case '"': out << "\\\""; break;
            case '\\': out << "\\\\"; break;
            case '\n': out << "\\n"; break;
            case '\r': out << "\\r"; break;
            case '\t': out << "\\t"; break;
            default:
                if (c < 0x20) {
                    static constexpr char hex[] = "0123456789abcdef";
                    out << "\\u00" << hex[c >> 4] << hex[c & 15];
                } else out << static_cast<char>(c);
            }
        }
        out << '"';
    }
    out << "],\n"
        << "  \"primitive_materials\": [";
    for (size_t i = 0; i < scene.primitives.size(); ++i) {
        if (i) out << ", ";
        out << scene.primitives[i].material;
    }
    out << "],\n"
        << "  \"primitive_count\": " << scene.primitives.size() << ",\n"
        << "  \"object_coverage\": ";
    if (coverageGrid > 0) {
        out << "{\"file\": \"<prefix>.object_coverage.u32le\", \"grid\": " << coverageGrid
            << ", \"samples_per_pixel\": " << coverageGrid * coverageGrid
            << ", \"record_format\": \"uint32 little-endian pixel_index, primitive_id, sample_count; sparse unique pairs\"},\n";
    } else out << "null,\n";
    out
        << "  \"depth\": \"ray parameter t in scene units; camera rays are unit length, so this is camera-to-hit distance; miss is 0\",\n"
        << "  \"position\": \"PFM RGB world-space hit position in scene units; miss is (0,0,0)\",\n"
        << "  \"normal\": \"PFM RGB, interpolated shading normal normalized to unit length; miss is (0,0,0)\",\n"
        << "  \"geometric_normal\": \"PFM RGB, oriented geometric surface normal before vertex-normal interpolation; miss is (0,0,0)\",\n"
        << "  \"albedo\": \"PFM RGB linear material color multiplied by the applicable albedo map at lod 0 after material UV scale/offset; miss is (0,0,0)\",\n"
        << "  \"uv\": \"PFM RGB, primitive UV in R,G and B=0; before material UV scale/offset; miss is (0,0,0)\",\n"
        << "  \"files\": {\"material_id\": \"<prefix>.material.u32le\", \"primitive_id\": \"<prefix>.primitive.u32le\", \"depth\": \"<prefix>.depth.pfm\", \"position\": \"<prefix>.position.pfm\", \"normal\": \"<prefix>.normal.pfm\", \"geometric_normal\": \"<prefix>.geometric_normal.pfm\", \"albedo\": \"<prefix>.albedo.pfm\", \"uv\": \"<prefix>.uv.pfm\"";
    if (coverageGrid > 0) out << ", \"object_coverage\": \"<prefix>.object_coverage.u32le\"";
    out << "}\n}\n";
    if (!out) throw std::runtime_error("failed writing " + path);
}
}

int main(int argc, char** argv) {
    if (argc < 3) {
        std::cerr << "usage: rt_aov scene.rt output_prefix [--overwrite] [--object-coverage-grid N] [--region X Y WIDTH HEIGHT] [--region-output full|crop]\n";
        return 2;
    }
    try {
        bool overwrite = false;
        int coverageGrid = 0;
        bool regionEnabled = false;
        int regionX = 0, regionY = 0, regionWidth = 0, regionHeight = 0;
        std::string regionOutputMode = "full";
        for (int i = 3; i < argc; ++i) {
            const std::string arg = argv[i];
            if (arg == "--overwrite") overwrite = true;
            else if (arg == "--object-coverage-grid" && i + 1 < argc) {
                const std::string value = argv[++i];
                size_t used = 0;
                const long parsed = std::stol(value, &used);
                if (used != value.size() || parsed < 1 || parsed > 16)
                    throw std::runtime_error("object coverage grid must be an integer in [1, 16]");
                coverageGrid = static_cast<int>(parsed);
            } else if (arg == "--region" && i + 4 < argc) {
                int* values[] = {&regionX, &regionY, &regionWidth, &regionHeight};
                for (int k = 0; k < 4; ++k) {
                    const std::string value = argv[++i];
                    size_t used = 0;
                    const long parsed = std::stol(value, &used);
                    if (used != value.size() || parsed < std::numeric_limits<int>::min() ||
                        parsed > std::numeric_limits<int>::max())
                        throw std::runtime_error("region values must be integers");
                    *values[k] = static_cast<int>(parsed);
                }
                regionEnabled = true;
            } else if (arg == "--region-output" && i + 1 < argc) {
                regionOutputMode = argv[++i];
                if (regionOutputMode != "full" && regionOutputMode != "crop")
                    throw std::runtime_error("--region-output must be full or crop");
            } else {
                std::cerr << "usage: rt_aov scene.rt output_prefix [--overwrite] [--object-coverage-grid N] [--region X Y WIDTH HEIGHT] [--region-output full|crop]\n";
                return 2;
            }
        }
        if (regionOutputMode == "crop" && !regionEnabled)
            throw std::runtime_error("--region-output crop requires --region");
        const std::string prefix = argv[2];
        if (!overwrite) {
            const char* suffixes[] = {".material.u32le", ".primitive.u32le", ".object_coverage.u32le", ".depth.pfm",
                                      ".position.pfm", ".normal.pfm", ".geometric_normal.pfm",
                                      ".albedo.pfm", ".uv.pfm", ".json"};
            for (const char* suffix : suffixes) {
                const std::string path = prefix + suffix;
                if (std::filesystem::exists(path))
                    throw std::runtime_error("refusing to overwrite existing AOV output " + path +
                                             " (pass --overwrite to replace the output set)");
            }
        }
        Scene scene;
        scene.load(argv[1]);
        if (scene.medium.enabled) throw std::runtime_error("rt_aov supports surface scenes only");
        if (!regionEnabled) {
            regionX = 0; regionY = 0; regionWidth = scene.width; regionHeight = scene.height;
        }
        const int64_t right = int64_t(regionX) + regionWidth;
        const int64_t bottom = int64_t(regionY) + regionHeight;
        if (regionX < 0 || regionY < 0 || regionWidth <= 0 || regionHeight <= 0 ||
            right > scene.width || bottom > scene.height)
            throw std::runtime_error("region must be a positive rectangle inside the scene canvas");
        scene.build();
        const CameraFrame camera = makeCameraFrame(scene);

        const std::filesystem::path parent = std::filesystem::path(prefix).parent_path();
        if (!parent.empty()) std::filesystem::create_directories(parent);

        const size_t pixelCount = size_t(scene.width) * size_t(scene.height);
        std::vector<uint32_t> materialIds(pixelCount, missId), primitiveIds(pixelCount, missId);
        const size_t pfmElements = pixelCount * 3;
        std::vector<float> depth(pfmElements), position(pfmElements), normal(pfmElements),
                           geometricNormal(pfmElements), albedo(pfmElements), uv(pfmElements);
        Stats stats;
        size_t hitPixels = 0;
        for (int y = regionY; y < regionY + regionHeight; ++y) {
            for (int x = regionX; x < regionX + regionWidth; ++x) {
                const size_t index = size_t(y) * size_t(scene.width) + size_t(x);
                const Ray ray = cameraRay(camera, double(x) + 0.5, double(y) + 0.5);
                Hit hit;
                if (!scene.intersect(ray, hit, stats, false, false, HitAttributes::Full)) continue;
                ++hitPixels;
                if (hit.primitive < 0 || size_t(hit.primitive) >= scene.primitives.size())
                    throw std::runtime_error("intersection returned invalid primitive index");
                const int material = scene.primitives[size_t(hit.primitive)].material;
                if (material < 0 || size_t(material) >= scene.materials.size())
                    throw std::runtime_error("primitive references invalid material index");
                primitiveIds[index] = static_cast<uint32_t>(hit.primitive);
                materialIds[index] = static_cast<uint32_t>(material);
                const Primitive& primitive = scene.primitives[size_t(hit.primitive)];
                const Material& surface = scene.materials[size_t(material)];
                const Vec hitDepth{hit.t, hit.t, hit.t};
                const Vec geometric = primitive.shape == Shape::Sphere
                    ? unit(hit.p - primitive.p)
                    : unit(cross(primitive.u, primitive.v));
                Vec baseColor = surface.color;
                if ((surface.kind == Kind::Diffuse || surface.kind == Kind::Unlit) &&
                    (surface.albedoMap >= 0 || !scene.albedoPixels.empty())) {
                    const double u = hit.uv[0] * surface.uvScale[0] + surface.uvOffset[0];
                    const double v = hit.uv[1] * surface.uvScale[1] + surface.uvOffset[1];
                    baseColor = baseColor * scene.sampleAlbedo(surface.albedoMap, u, v, 0);
                }
                storePfmValue(depth, index, hitDepth, "depth");
                storePfmValue(position, index, hit.p, "position");
                storePfmValue(normal, index, hit.n, "normal");
                storePfmValue(geometricNormal, index, geometric, "geometric_normal");
                storePfmValue(albedo, index, baseColor, "albedo");
                storePfmValue(uv, index, {hit.uv[0], hit.uv[1], 0}, "uv");
            }
        }
        const bool cropOutput = regionOutputMode == "crop";
        const int outputWidth = cropOutput ? regionWidth : scene.width;
        const int outputHeight = cropOutput ? regionHeight : scene.height;
        auto outputIds = [&](const std::vector<uint32_t>& source) {
            if (cropOutput)
                return cropImageRegion(source, size_t(scene.width), size_t(scene.height),
                                       size_t(regionX), size_t(regionY),
                                       size_t(regionWidth), size_t(regionHeight));
            return source;
        };
        auto outputRgb = [&](const std::vector<float>& source) {
            return cropOutput ? cropRgb(source, scene.width, scene.height, regionX, regionY,
                                        regionWidth, regionHeight) : source;
        };
        std::vector<uint32_t> croppedMaterialIds, croppedPrimitiveIds;
        const std::vector<uint32_t>* outMaterialIds = &materialIds;
        const std::vector<uint32_t>* outPrimitiveIds = &primitiveIds;
        if (cropOutput) {
            croppedMaterialIds = outputIds(materialIds);
            croppedPrimitiveIds = outputIds(primitiveIds);
            outMaterialIds = &croppedMaterialIds;
            outPrimitiveIds = &croppedPrimitiveIds;
        }
        writeIds(prefix + ".material.u32le", *outMaterialIds);
        writeIds(prefix + ".primitive.u32le", *outPrimitiveIds);
        if (coverageGrid > 0)
            writeObjectCoverage(prefix + ".object_coverage.u32le", scene, camera, coverageGrid,
                                stats, regionX, regionY, regionWidth, regionHeight, cropOutput);
        writePfmRows(prefix + ".depth.pfm", outputWidth, outputHeight, outputRgb(depth));
        writePfmRows(prefix + ".position.pfm", outputWidth, outputHeight, outputRgb(position));
        writePfmRows(prefix + ".normal.pfm", outputWidth, outputHeight, outputRgb(normal));
        writePfmRows(prefix + ".geometric_normal.pfm", outputWidth, outputHeight, outputRgb(geometricNormal));
        writePfmRows(prefix + ".albedo.pfm", outputWidth, outputHeight, outputRgb(albedo));
        writePfmRows(prefix + ".uv.pfm", outputWidth, outputHeight, outputRgb(uv));
        writeMetadata(prefix + ".json", scene, coverageGrid, outputWidth, outputHeight,
                      regionEnabled, regionX, regionY, regionWidth, regionHeight, cropOutput);
        const size_t totalPixels = size_t(outputWidth) * size_t(outputHeight);
        std::cout << "wrote " << outputWidth << "x" << outputHeight << " AOVs; hit_pixels=" << hitPixels
                  << " miss_pixels=" << (totalPixels - hitPixels) << '\n';
    } catch (const std::exception& e) {
        std::cerr << "rt_aov: " << e.what() << '\n';
        return 1;
    }
}
