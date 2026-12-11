/*
 * Copyright © 2026 Swiss National Data and Service Center for the Humanities
 * and/or DaSCH Service Platform contributors. SPDX-License-Identifier:
 * AGPL-3.0-or-later
 */

// Valid pyramid TIFFs whose levels differ in photometric interpretation,
// compression, planar configuration or bit depth within one element width
// decode at every level. Guards the pyramid-level element-width check in
// `SipiIOTiff::read_image` against rejecting them.

#include "gtest/gtest.h"

#include "format_handlers/SipiIOTiff.h"
#include "iiifparser/SipiSize.h"
#include "image/SipiImage.h"
#include "observability/metrics.h"

#include "tiffio.h"

#include <algorithm>
#include <array>
#include <cstdint>
#include <cstdlib>
#include <filesystem>
#include <memory>
#include <string>
#include <vector>

namespace {

enum class Layout { Strips, Tiles, Separate };

// One pyramid level, filled with one flat colour so a read proves which level
// it decoded: `read_image` scales to the requested size whatever level it used.
struct Level
{
  uint16_t photometric;
  uint16_t compression;
  uint16_t bps;
  Layout layout;
  std::array<uint8_t, 3> colour;
};

struct Pyramid
{
  const char *name;
  uint16_t samples;
  std::array<Level, 3> levels;
};

constexpr std::array<uint32_t, 3> kSides{ 64, 32, 16 };
constexpr uint32_t kBlock = 16;

std::string scratch_path(const std::string &name)
{
  const char *dir = std::getenv("TEST_TMPDIR");
  return std::string(dir ? dir : "/tmp") + "/" + name;
}

bool write_level(TIFF *tif, const Level &level, uint16_t samples, uint32_t side, bool reduced)
{
  TIFFSetField(tif, TIFFTAG_SUBFILETYPE, reduced ? static_cast<uint32_t>(FILETYPE_REDUCEDIMAGE) : 0U);
  TIFFSetField(tif, TIFFTAG_IMAGEWIDTH, side);
  TIFFSetField(tif, TIFFTAG_IMAGELENGTH, side);
  TIFFSetField(tif, TIFFTAG_SAMPLESPERPIXEL, samples);
  TIFFSetField(tif, TIFFTAG_BITSPERSAMPLE, level.bps);
  TIFFSetField(
    tif, TIFFTAG_PLANARCONFIG, level.layout == Layout::Separate ? PLANARCONFIG_SEPARATE : PLANARCONFIG_CONTIG);
  TIFFSetField(tif, TIFFTAG_COMPRESSION, level.compression);
  TIFFSetField(tif, TIFFTAG_PHOTOMETRIC, level.photometric);
  if (level.compression == COMPRESSION_JPEG) {
    TIFFSetField(tif, TIFFTAG_JPEGQUALITY, 90);
    TIFFSetField(tif, TIFFTAG_JPEGCOLORMODE, JPEGCOLORMODE_RGB);
  }

  if (level.layout == Layout::Tiles) {
    TIFFSetField(tif, TIFFTAG_TILEWIDTH, kBlock);
    TIFFSetField(tif, TIFFTAG_TILELENGTH, kBlock);
    std::vector<uint8_t> tile(static_cast<size_t>(kBlock) * kBlock * samples);
    for (size_t i = 0; i < tile.size(); ++i) { tile[i] = level.colour[i % samples]; }
    for (uint32_t y = 0; y < side; y += kBlock) {
      for (uint32_t x = 0; x < side; x += kBlock) {
        if (TIFFWriteTile(tif, tile.data(), x, y, 0, 0) < 0) { return false; }
      }
    }
    return TIFFWriteDirectory(tif) == 1;
  }

  TIFFSetField(tif, TIFFTAG_ROWSPERSTRIP, kBlock);
  if (level.layout == Layout::Separate) {
    std::vector<uint8_t> row(side);
    for (uint16_t s = 0; s < samples; ++s) {
      std::fill(row.begin(), row.end(), level.colour[s]);
      for (uint32_t y = 0; y < side; ++y) {
        if (TIFFWriteScanline(tif, row.data(), y, s) < 0) { return false; }
      }
    }
  } else if (level.bps == 16) {
    std::vector<uint16_t> row(static_cast<size_t>(side) * samples);
    for (size_t i = 0; i < row.size(); ++i) { row[i] = static_cast<uint16_t>(level.colour[i % samples] * 257); }
    for (uint32_t y = 0; y < side; ++y) {
      if (TIFFWriteScanline(tif, row.data(), y, 0) < 0) { return false; }
    }
  } else if (level.bps == 12) {
    // One sample per pixel: two 12-bit samples pack into three bytes, high bits first.
    const uint16_t v = static_cast<uint16_t>(level.colour[0] << 4);
    std::vector<uint8_t> row(static_cast<size_t>(side) * 3 / 2);
    for (size_t i = 0; i < row.size(); i += 3) {
      row[i] = static_cast<uint8_t>(v >> 4);
      row[i + 1] = static_cast<uint8_t>(((v & 0xF) << 4) | (v >> 8));
      row[i + 2] = static_cast<uint8_t>(v & 0xFF);
    }
    for (uint32_t y = 0; y < side; ++y) {
      if (TIFFWriteScanline(tif, row.data(), y, 0) < 0) { return false; }
    }
  } else if (level.bps == 1) {
    std::vector<uint8_t> row((side + 7) / 8, level.colour[0] != 0 ? 0xFF : 0x00);
    for (uint32_t y = 0; y < side; ++y) {
      if (TIFFWriteScanline(tif, row.data(), y, 0) < 0) { return false; }
    }
  } else {
    std::vector<uint8_t> row(static_cast<size_t>(side) * samples);
    for (size_t i = 0; i < row.size(); ++i) { row[i] = level.colour[i % samples]; }
    for (uint32_t y = 0; y < side; ++y) {
      if (TIFFWriteScanline(tif, row.data(), y, 0) < 0) { return false; }
    }
  }
  return TIFFWriteDirectory(tif) == 1;
}

bool write_pyramid(const std::string &path, const Pyramid &pyramid)
{
  TIFF *tif = TIFFOpen(path.c_str(), "w");
  if (tif == nullptr) { return false; }
  bool ok = true;
  for (size_t i = 0; i < pyramid.levels.size() && ok; ++i) {
    ok = write_level(tif, pyramid.levels[i], pyramid.samples, kSides[i], i > 0);
  }
  TIFFClose(tif);
  return ok;
}

// The sample value a level decodes to: 16-bit samples were written as
// colour * 257, 12-bit ones as colour << 4 and widen to 16 bits by another << 4.
int expected_sample(const Level &level, uint16_t c)
{
  switch (level.bps) {
  case 16:
    return level.colour[c] * 257;
  case 12:
    return level.colour[c] << 8;
  default:
    return level.colour[c];
  }
}

constexpr std::array<uint8_t, 3> kRed{ 200, 40, 40 };
constexpr std::array<uint8_t, 3> kGreen{ 40, 200, 40 };
constexpr std::array<uint8_t, 3> kBlue{ 40, 40, 200 };

const std::array<Pyramid, 5> kPyramids{ {
  { "jpeg_ycbcr",
    3,
    { { { PHOTOMETRIC_YCBCR, COMPRESSION_JPEG, 8, Layout::Tiles, kRed },
      { PHOTOMETRIC_YCBCR, COMPRESSION_JPEG, 8, Layout::Strips, kGreen },
      { PHOTOMETRIC_YCBCR, COMPRESSION_JPEG, 8, Layout::Strips, kBlue } } } },
  { "mixed",
    3,
    { { { PHOTOMETRIC_YCBCR, COMPRESSION_JPEG, 8, Layout::Strips, kRed },
      { PHOTOMETRIC_RGB, COMPRESSION_NONE, 8, Layout::Strips, kGreen },
      { PHOTOMETRIC_RGB, COMPRESSION_ADOBE_DEFLATE, 8, Layout::Strips, kBlue } } } },
  { "bitonal",
    1,
    { { { PHOTOMETRIC_MINISBLACK, COMPRESSION_NONE, 1, Layout::Strips, { 255, 0, 0 } },
      { PHOTOMETRIC_MINISBLACK, COMPRESSION_NONE, 8, Layout::Strips, { 120, 0, 0 } },
      { PHOTOMETRIC_MINISBLACK, COMPRESSION_NONE, 8, Layout::Strips, { 60, 0, 0 } } } } },
  { "wide",
    1,
    { { { PHOTOMETRIC_MINISBLACK, COMPRESSION_NONE, 16, Layout::Strips, { 200, 0, 0 } },
      { PHOTOMETRIC_MINISBLACK, COMPRESSION_NONE, 16, Layout::Strips, { 120, 0, 0 } },
      { PHOTOMETRIC_MINISBLACK, COMPRESSION_NONE, 12, Layout::Strips, { 60, 0, 0 } } } } },
  { "planar",
    3,
    { { { PHOTOMETRIC_RGB, COMPRESSION_NONE, 8, Layout::Strips, kRed },
      { PHOTOMETRIC_RGB, COMPRESSION_ADOBE_DEFLATE, 8, Layout::Separate, kGreen },
      { PHOTOMETRIC_RGB, COMPRESSION_NONE, 8, Layout::Separate, kBlue } } } },
} };

}// namespace

TEST(TiffPyramidLevel, ValidPyramidsDecodeAtEveryLevel)
{
  Sipi::SipiIOTiff::initLibrary();
  auto &reduced_decodes = Sipi::observability::Metrics::instance().tiff_pyramid_reduced_decodes_total;

  for (const auto &pyramid : kPyramids) {
    const std::string path = scratch_path(std::string("tiff_pyramid_level_") + pyramid.name + ".tif");
    ASSERT_TRUE(write_pyramid(path, pyramid)) << pyramid.name;

    for (size_t i = 0; i < pyramid.levels.size(); ++i) {
      const Level &level = pyramid.levels[i];
      const uint32_t side = kSides[i];
      SCOPED_TRACE(std::string(pyramid.name) + " level " + std::to_string(i));

      const std::shared_ptr<Sipi::SipiSize> size =
        i == 0 ? nullptr : std::make_shared<Sipi::SipiSize>(std::to_string(side) + "," + std::to_string(side));
      const double before = reduced_decodes.Value();
      Sipi::SipiImage img;
      const auto r = img.read(path, nullptr, size);
      ASSERT_TRUE(r.has_value()) << r.error().diagnostic_message();
      EXPECT_EQ(img.getNx(), side);
      EXPECT_EQ(img.getNy(), side);
      EXPECT_DOUBLE_EQ(reduced_decodes.Value(), before + (i == 0 ? 0.0 : 1.0));

      ASSERT_EQ(img.getNc(), pyramid.samples);
      const int tolerance = level.compression == COMPRESSION_JPEG ? 3 : 0;
      for (uint16_t c = 0; c < pyramid.samples; ++c) {
        EXPECT_NEAR(img.getPixel(side / 2, side / 2, c), expected_sample(level, c), tolerance) << "channel " << c;
      }
    }
    std::error_code ec;
    std::filesystem::remove(path, ec);
  }
}
